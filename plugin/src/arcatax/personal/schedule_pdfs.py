"""Fill the official IRS Schedules 1, 1-A, 2, 3, A, B, C, D, E, EIC, SE and 8812 and Forms 2441, 4562, 5329, 7203, 8582, 8863, 8880, 8889, 8949, 8959, 8960, 8962, 8995 and 8995-A from a calculated return. Numbers only, like Form 1040.

A schedule is written only when its total agrees with the Form 1040 line it feeds, and every field used still carries the
description recorded in ``rules/<year>/pdf_fields_1040_schedules.json``. Otherwise it is skipped with the reason, so a
figure is never put on the wrong line and a schedule never disagrees with the Form 1040 next to it.
"""

from __future__ import annotations

import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import date
import math
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from ..core.form_gate import is_tested
from ..core.paths import ensure_private_dir, field_map_path, returns_dir, templates_dir
from ..core.pdf_filler import MAX_DOWNLOAD_BYTES, field_descriptions
from .eitc import qualifying_children
from .engine import load_rules, rnd, standard_mileage
from ..core import depreciation
from . import asset_books, home_sale
from .schema import Form1099B, Owner, TaxReturnState

ZERO = Decimal(0)
# form -> (name, irs.gov file stem, pattern that finds the tax year on page 1)
FORMS = {
    "schedule_1": ("Schedule 1", "f1040s1", r"SCHEDULE 1\s*\(Form 1040\)\s*(\d{4})"),
    "schedule_1a": ("Schedule 1-A", "f1040s1a", r"SCHEDULE 1-A[\s\S]{0,200}?\b(20\d{2})\b"),
    "schedule_a": ("Schedule A", "f1040sa", r"SCHEDULE A \(Form 1040\)\s*(\d{4})"),
    "schedule_b": ("Schedule B", "f1040sb", r"SCHEDULE B[\s\S]{0,200}?\b(20\d{2})\b"),
    "schedule_8812": ("Schedule 8812", "f1040s8", r"SCHEDULE 8812[\s\S]{0,200}?\b(20\d{2})\b"),
    "schedule_eic": ("Schedule EIC", "f1040sei", r"SCHEDULE EIC[\s\S]{0,300}?\b(20\d{2})\b"),
    "schedule_c": ("Schedule C", "f1040sc", r"SCHEDULE C[\s\S]{0,300}?\b(20\d{2})\b"),
    "schedule_d": ("Schedule D", "f1040sd", r"SCHEDULE D[\s\S]{0,300}?\b(20\d{2})\b"),
    "schedule_f": ("Schedule F", "f1040sf", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "schedule_e": ("Schedule E", "f1040se", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "schedule_2": ("Schedule 2", "f1040s2", r"SCHEDULE 2\s*\(Form 1040\)\s*(\d{4})"),
    "schedule_3": ("Schedule 3", "f1040s3", r"SCHEDULE 3\s*\(Form 1040\)\s*(\d{4})"),
    "schedule_se": ("Schedule SE", "f1040sse", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_2441": ("Form 2441", "f2441", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_8863": ("Form 8863", "f8863", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_5329": ("Form 5329", "f5329", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_8962": ("Form 8962", "f8962", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_8880": ("Form 8880", "f8880", r"OMB No\.\s*1545-0074\s*(\d{4})"),
    "form_7203": ("Form 7203", "f7203", r"Rev\.\s*December\s*(\d{4})"),
    "form_8949": ("Form 8949", "f8949", r"Form\s*8949\s*(\d{4})"),
    "form_8582": ("Form 8582", "f8582", r"Form\s*8582\s*(\d{4})"),
    "form_8889": ("Form 8889", "f8889", r"OMB No\.\s*1545-\d{4}\s*(\d{4})"),
    "form_4562": ("Form 4562", "f4562", r"OMB No\.\s*1545-\d{4}\s*(\d{4})"),
    "form_8995": ("Form 8995", "f8995", r"Form\s*8995\s*(\d{4})"),
    "form_8995a": ("Form 8995-A", "f8995a", r"Form\s*8995-A\s*(\d{4})"),
    "form_4797": ("Form 4797", "f4797", r"(?:1545-0184|Form\s*4797)\s*(\d{4})"),
    "form_1125a": ("Form 1125-A", "f1125a", r"Rev\.\s*11-(\d{4})"),
    "form_8825": ("Form 8825", "f8825", r"Rev\.\s*12-(\d{4})"),
    "schedule_d_1120s": ("Schedule D (Form 1120-S)", "f1120ssd", r"Schedule D \(Form 1120-S\)\s*(\d{4})"),
    "schedule_d_1065": ("Schedule D (Form 1065)", "f1065sd", r"Schedule D \(Form 1065\)\s*(\d{4})"),
    "form_8959": ("Form 8959", "f8959", r"Form\s*8959\s*(\d{4})"),
    "form_8960": ("Form 8960", "f8960", r"OMB No\.\s*1545-\d{4}\s*(\d{4})"),
    # Filled by admin_forms.py, not as part of the return
    "form_4868": ("Form 4868", "f4868", r"Form\s*4868\s*(\d{4})"),
    "form_1040v": ("Form 1040-V", "f1040v", r"(20\d{2})\s*Form\s*1040-V"),
    "form_1040es": ("Form 1040-ES", "f1040es", r"(20\d{2})\s*Form\s*1040-ES"),
    "form_1040x": ("Form 1040-X", "f1040x", r"Rev\.\s*December\s*(\d{4})"),
}
# Each line is rounded on its own while a total is rounded once from cents, so sums may differ by a dollar or two.
ROUNDING = Decimal(2)


@dataclass
class Schedule:
    form: str
    lines: dict[str, Any]
    suffix: str = ""
    skip: str = ""           # why it cannot be filled; empty when it can


def _nonzero(lines: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in lines.items() if v}


def _disagrees(total: Decimal, expected: Decimal, what: str) -> str:
    if abs(total - expected) <= ROUNDING:
        return ""
    return (f"Its lines add to {total} but {what} is {expected}, so ArcaTax has an amount it cannot place on this "
            "schedule. Use the filing guide.")


def _schedule_1(s: TaxReturnState, r: dict[str, Any], notes: list[str]) -> Schedule:
    business = rnd(sum((x["net_profit"] for x in r["schedule_c"]), ZERO))
    farm = rnd(sum((x["net_profit"] for x in r["schedule_f"]), ZERO))
    sch_e = r["schedule_e"]["nonpassive_total"] + r["schedule_e"]["passive_allowed"]
    hsa_income = rnd(sum((f["line_16"] for f in r["form_8889"]), ZERO))
    income = r["schedule_1_income"]
    other, gambling = income["other"], income["gambling_winnings"]
    refund, unemployment = income["taxable_state_refund"], income["unemployment"]
    excluded = sum((x["total"] for x in r["form_2555"]), ZERO)
    line_9 = hsa_income + gambling + other - excluded + (r["form_982"] or {}).get("income", ZERO)
    adj, computed = s.adjustments, r["schedule_1_adjustments"]
    part_2 = {
        "13": rnd(adj.hsa_deduction + sum((f["line_13"] for f in r["form_8889"]), ZERO)),
        "15": computed["se_tax_deduction"], "16": computed["sep_solo_401k"],
        "17": computed["self_employed_health_insurance"],
        "20": computed["ira"], "21": computed["student_loan"], "24z": rnd(adj.other_adjustments),
        "24k": computed["trust_excess_deductions"],
    }
    part_2["25"] = part_2["24z"] + part_2["24k"]
    total_2 = sum((v for k, v in part_2.items() if k != "25"), ZERO)
    sold_gain = (r.get("form_4797") or {}).get("ordinary", ZERO)
    lines = {"1": refund, "3": business, "4": sold_gain, "5": sch_e, "6": farm, "7": unemployment, "8b": gambling, "8c": (r["form_982"] or {}).get("income", ZERO), "8d": excluded, "8f": hsa_income,
             "8z": other, "9": line_9, "10": r["line_8"],
             **part_2, "26": r["line_10"]}
    if other:
        lines["8z.type"] = "Other income"
        notes.append("Schedule 1 line 8z holds 'other income'. Replace 'Other income' with what it is.")
    if part_2["24z"]:
        lines["24z.type"] = "Other adjustments"
        notes.append("Schedule 1 line 24z holds your pre-computed 'other adjustments'. Move each amount to its own line.")
    skip = (_disagrees(business + farm + sold_gain + sch_e + refund + unemployment + line_9, r["line_8"], "Form 1040 line 8")
            or _disagrees(total_2, r["line_10"], "Form 1040 line 10"))
    return Schedule("schedule_1", _nonzero(lines), skip=skip)


def _schedule_2(r: dict[str, Any], notes: list[str]) -> Schedule:
    early = r["schedule_2"]["line_8_additional_tax_on_retirement_distributions"]   # line 5 on the 2026 form
    hsa_tax = rnd(sum((f["line_17b"] for f in r["form_8889"]), ZERO))
    lines = {
        "4": r["schedule_se"]["total_se_tax"], "5": early, "6": r["form_8960"]["niit"],
        "11": r["form_8959"]["tax_on_se_income"], "13c": hsa_tax, "14": hsa_tax,
        "17b": r["form_8959"]["tax_on_wages"],
    }
    tips = sum((x["tax"] for x in r["uncollected_wages"] if x["kind"] == "unreported_tips"), ZERO)
    misclassified = sum((x["tax"] for x in r["uncollected_wages"] if x["kind"] == "misclassified_wages"), ZERO)
    lines |= {"16a": tips, "16b": misclassified, "16c": tips + misclassified,
              "17a": (r["schedule_h"] or {}).get("total", ZERO)}
    lines["15"] = lines["4"] + lines["5"] + lines["6"] + lines["11"] + lines["14"]
    lines["17d"] = lines["17a"] + lines["17b"]
    lines["20"] = lines["16c"] + lines["17d"]
    lines["21"] = lines["15"] + lines["20"]
    if early and not r["schedule_2"]["form_5329_required"]:
        notes.append("Schedule 2 line 5: tick the box that says Form 5329 is not required.")
    skip = _disagrees(lines["21"], r["line_23"], "Form 1040 line 23")
    repaid = r["form_8962"]["repayment"]
    lines |= {"1a": repaid, "1z": repaid, "3": repaid}
    if r["line_17"] != repaid:
        skip = "Form 1040 line 17 has an amount that ArcaTax cannot place on this schedule. Use the filing guide."
    lines["21"] = r["line_23"]
    return Schedule("schedule_2", _nonzero(lines), skip=skip)


def _schedule_3(r: dict[str, Any]) -> Schedule:
    # The foreign tax credit (line 1) is the only nonrefundable credit computed, so it is also the line 8 total.
    care = r["form_2441"]["credit"]
    lines = {"1": r["schedule_3_line_1"], "2": care, "3": r["form_8863"]["nonrefundable"],
             "4": r["form_8880"]["credit"], "6c": r["other_credits"]["adoption"], "6d": r["other_credits"]["elderly"],
             "6j": r["other_credits"]["charger"], "7": sum((r["other_credits"][k] for k in ("adoption", "elderly", "charger")), ZERO),
             "8": r["line_20"], "9": r["form_8962"]["net"],
             "11": r["schedule_3_line_11"], "15": r["line_31"]}
    return Schedule("schedule_3", _nonzero(lines))


def _schedule_se(s: TaxReturnState, r: dict[str, Any], owner: str, d: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    rates, se = rules["social_security"], rules["self_employment"]
    profit, earnings, tax = rnd(d["net_profit"]), d["net_se_earnings"], d["se_tax"]
    wages = rnd(sum((w.box3_ss_wages + w.box7_ss_tips for w in s.w2s if w.owner == Owner(owner)), ZERO))
    base = rnd(rates["wage_base"])
    room = max(ZERO, base - wages)
    line_10 = rnd(min(earnings, room) * rates["self_employed_rate"])
    line_11 = tax - line_10          # the engine rounds the two parts together, the form one at a time
    # Line 7, the wage base, is preprinted on the form.
    farm = rnd(d.get("farm_profit", ZERO))
    lines: dict[str, Any] = {"1a": farm, "2": profit - farm, "3": profit, "4a": earnings, "4c": earnings, "6": earnings,
                             "8a": wages, "8d": wages, "9": room, "10": line_10, "11": line_11, "12": tax,
                             "13": rnd(tax * se["deductible_fraction"])}
    lines = _nonzero(lines)
    if not room:
        lines["9"] = lines["10"] = ZERO
    skip = ""
    if (abs(earnings - rnd(d["net_profit"] * se["earnings_factor"])) > ROUNDING
            or abs(line_11 - rnd(earnings * rules["medicare"]["self_employed_rate"])) > ROUNDING):
        skip = ("This person has self-employment earnings that are not plain Schedule C profit, which ArcaTax cannot "
                "place on this schedule. Use the filing guide.")
    return Schedule("schedule_se", lines, suffix=f"_{owner}", skip=skip)


def _form_8889(s: TaxReturnState, f: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    h, owner = rules["hsa"], f["owner"]
    account = next(a for a in s.hsa if a.owner.value == owner)
    born = s.profile.taxpayer_birth_year if owner == "taxpayer" else s.profile.spouse_birth_year
    married = s.profile.filing_status.value in ("mfj", "mfs")
    months = account.months_self_only + account.months_family
    catch_up = rnd(h["catch_up"] * months / 12) if s.tax_year - born >= h["catch_up_age"] else ZERO
    # A married person with family coverage shows the age-55 catch-up on line 7, everyone else inside line 3.
    line_7 = catch_up if married and account.months_family else ZERO
    line_3 = f["line_3"] - line_7
    lines = {"2": f["line_2"], "3": line_3, "5": line_3, "6": line_3, "7": line_7, "8": f["line_8"], "9": f["line_9"],
             "11": f["line_9"], "12": f["line_12"], "13": f["line_13"], "14a": f["line_14a"],
             "14b": f["line_14a"] - f["line_14c"], "14c": f["line_14c"], "15": f["line_15"], "16": f["line_16"],
             "17b": f["line_17b"]}
    skip = ""
    if len(s.hsa) == 2 and any(a.months_family for a in s.hsa):
        skip = "Both spouses share a family limit, which ArcaTax does not split onto lines 3 and 6. Use the filing guide."
    lines = _nonzero(lines)
    lines["13"] = f["line_13"]                    # the deduction is stated even when it is zero
    return Schedule("form_8889", lines, suffix=f"_{owner}", skip=skip)


def _form_8959(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    f, am = r["form_8959"], rules["additional_medicare"]
    threshold = rnd(f["threshold"])
    wages = f["medicare_wages"]
    earnings = sum((d["net_se_earnings"] for d in r["schedule_se"]["by_person"].values()), ZERO)
    withheld = rnd(sum((w.box6_medicare_withheld for w in s.w2s), ZERO))
    regular = rnd(wages * rules["medicare"]["employee_rate"])
    lines: dict[str, Any] = {
        "1": wages, "4": wages, "5": threshold, "6": max(ZERO, wages - threshold), "7": f["tax_on_wages"],
        "12": f["tax_on_wages"], "19": withheld, "20": wages, "21": regular, "22": f["withheld_credit"],
        "24": f["withheld_credit"],
    }
    if earnings:
        left = max(ZERO, threshold - wages)
        lines |= {"13": earnings, "14": threshold, "15": wages, "16": left, "17": max(ZERO, earnings - left),
                  "18": f["tax_on_se_income"]}
    skip = ""
    if (abs(lines.get("17", ZERO) * am["rate"] - f["tax_on_se_income"]) > ROUNDING
            or abs(lines["6"] * am["rate"] - f["tax_on_wages"]) > ROUNDING):
        skip = "Its lines do not reproduce the tax on Form 1040. Use the filing guide."
    return Schedule("form_8959", _nonzero(lines), skip=skip)


def _form_8960(r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    f = r["form_8960"]
    rental = r["schedule_e"]["passive_allowed"] + f["royalties"]
    total = r["line_2b"] + r["line_3b"] + rental + r["line_7"]
    threshold, magi = rnd(f["threshold"]), f["magi"]
    excess = max(ZERO, magi - threshold)
    lines = {"1": r["line_2b"], "2": r["line_3b"], "4a": rental, "4c": rental, "5a": r["line_7"], "5d": r["line_7"],
             "8": total, "12": f["net_investment_income"], "13": magi, "14": threshold, "15": excess,
             "16": min(f["net_investment_income"], excess), "17": f["niit"]}
    skip = ""
    if (abs(total - f["net_investment_income"]) > ROUNDING
            or abs(lines["16"] * rules["niit"]["rate"] - f["niit"]) > ROUNDING):
        skip = "Its lines do not reproduce the net investment income on Form 1040. Use the filing guide."
    return Schedule("form_8960", _nonzero(lines), skip=skip)


def _schedule_1a(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    """Parts I to VI. The employer, business and vehicle rows of Parts II to IV are left for the filer."""
    sr, p, status = rules["senior_deduction"], s.profile, s.profile.filing_status.value
    agi = r["line_11"]
    threshold = rnd(sr["phaseout_threshold"].get(status, sr["phaseout_threshold"]["default"]))
    excess = max(ZERO, agi - threshold)
    cut = rnd(excess * sr["phaseout_rate"])
    each = max(ZERO, rnd(sr["amount_per_person"]) - cut)
    born = [p.taxpayer_birth_year] + ([p.spouse_birth_year] if status == "mfj" else [None])
    mine, spouse = (each if b and s.tax_year - b >= 65 else ZERO for b in born)
    lines = {"1": agi, "3": agi, "37": agi, "38": threshold, "39": excess, "40": cut, "41": each,
             "42a": mine, "42b": spouse, "43": mine + spouse, "44": r["line_13a"]}
    if not r["line_13a"] - mine - spouse:
        return Schedule("schedule_1a", _nonzero(lines), skip=_disagrees(mine + spouse, r["line_13a"], "Its total"))
    d, cfg, joint = r["schedule_1a"], rules["new_deductions"], "mfj" if status == "mfj" else "default"
    if not mine + spouse:
        for k in ("37", "38", "39", "40", "41"):
            lines.pop(k)

    def part(first: int, amount: Decimal, cap: Decimal, key: str, result: Decimal, step_size: Decimal) -> None:
        """Smaller-of line, MAGI, threshold, excess, steps, reduction and result, on consecutive lines."""
        capped = min(amount, cap)
        limit = rnd(cfg[key]["threshold"][joint])
        over = max(ZERO, agi - limit)
        steps = (over / 1000).to_integral_value(rounding=ROUND_CEILING if key == "car_loan" else ROUND_FLOOR)
        values = [capped, agi, limit, over] + ([steps, rnd(steps * step_size), result] if over else [ZERO, ZERO, result])
        lines.update({str(first + i): v for i, v in enumerate(values)})

    if d["tips"] or d["overtime"] or d["car_loan"]:
        if d["tips"]:
            lines.update({"5": d["tips_entered"], "8": d["tips_entered"]})
            part(9, d["tips_entered"], rnd(cfg["tips"]["max"][joint]), "tips", d["tips"], cfg["tips"]["per_1000"])
        if d["overtime"]:
            lines.update({"17": d["overtime_entered"], "20": d["overtime_entered"]})
            part(21, d["overtime_entered"], rnd(cfg["overtime"]["max"][joint]), "overtime", d["overtime"],
                 cfg["overtime"]["per_1000"])
        if d["car_loan"]:
            lines["29"] = d["car_loan_interest_entered"]
            part(30, d["car_loan_interest_entered"], rnd(cfg["car_loan"]["max"]), "car_loan", d["car_loan"],
                 cfg["car_loan"]["per_1000"])
    skip = _disagrees(mine + spouse + d["tips"] + d["overtime"] + d["car_loan"], r["line_13a"], "Its total")
    nd = s.new_deductions
    if nd and (nd.self_employed_tips or nd.overtime_not_on_w2):
        skip = ("Self-employment tips and overtime not on a W-2 go on business rows that ArcaTax does not fill. The "
                "filing guide gives the amounts for lines 15, 27 and 36.")
    return Schedule("schedule_1a", _nonzero(lines), skip=skip)


def _schedule_a(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    a, it = r["schedule_a"], s.itemized or ItemizedDeductions()
    agi = r["line_11"]
    medical = rnd(it.medical_and_dental)
    floor = rnd(max(ZERO, agi) * rules["medical"]["agi_floor_pct"]) if medical else ZERO
    cash = rnd(it.charity_cash + sum((p["charity"] for p in r["partnerships"]), ZERO))
    interest = a["mortgage_interest"] + a["investment_interest"]
    casualty = rnd(it.casualty_loss_disaster)
    lines = {"1": medical, "2": agi if medical else ZERO, "3": floor, "4": a["medical_after_floor"],
             "5a": rnd(it.state_local_income_or_sales_tax), "5b": rnd(it.real_estate_taxes),
             "5c": rnd(it.personal_property_taxes), "5d": a["salt_paid"], "5e": a["salt_deductible"],
             "7": a["salt_deductible"], "8a": a["mortgage_interest"], "8e": a["mortgage_interest"],
             "9": a["investment_interest"], "10": interest, "11": cash, "12": rnd(it.charity_noncash),
             "15": a["charity_after_floor"], "16": casualty, "18": a["total"]}
    added = a["medical_after_floor"] + a["salt_deductible"] + interest + a["charity_after_floor"] + casualty
    skip = "" if a.get("limitation") else _disagrees(added, a["total"], "Line 18")
    if it.other_itemized or a.get("gambling_losses"):
        skip = "Other itemized deductions go on line 17 by type, which ArcaTax does not ask. Use the filing guide."
    return Schedule("schedule_a", _nonzero(lines), skip=skip)


def _schedule_b(s: TaxReturnState, r: dict[str, Any]) -> Schedule:
    ints = [(i.payer, i.box1_interest + i.box3_us_obligations_interest) for i in s.forms_1099
            if i.form_type == "1099-INT"]
    divs = [(d.payer, d.box1a_ordinary_dividends) for d in s.forms_1099 if d.form_type == "1099-DIV"]
    ints += [(k.label, k.box4_interest) for k in s.k1_1120s] + [(k.label, k.box5_interest) for k in s.k1_1065]
    divs += [(k.label, k.box5a_ordinary_dividends) for k in s.k1_1120s]
    divs += [(k.label, k.box6a_ordinary_dividends) for k in s.k1_1065]
    ints += [(t.label, t.box1_interest) for t in s.k1_1041]
    divs += [(t.label, t.box2a_ordinary_dividends) for t in s.k1_1041]
    lines: dict[str, Any] = {}
    skip = ""
    for part, rows, size, totals, line in (("1", ints, 14, ("2", "4"), "line_2b"),
                                           ("5", divs, 15, ("6",), "line_3b")):
        rows = [(name, rnd(amount)) for name, amount in rows if rnd(amount)]
        if len(rows) > size:
            skip = "There are more payers than the form has rows. Attach a statement, using the filing guide."
        for n, (name, amount) in enumerate(rows[:size], 1):
            lines |= {f"name_{part}_{n}": name, f"amount_{part}_{n}": amount}
        if rows:
            lines |= {t: sum((a for _, a in rows), ZERO) for t in totals}
        total = sum((a for _, a in rows), ZERO)
        if abs(total - r[line]) > ROUNDING + len(rows) // 2:
            skip = skip or _disagrees(total, r[line], "Its payer rows")
    return Schedule("schedule_b", lines, skip=skip)


def _schedule_8812(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    c, ctc, status = r["credits"], rules["child_tax_credit"], s.profile.filing_status.value
    kids, others, agi = c["qualifying_children"], c["other_dependents"], r["line_11"]
    threshold = rnd(ctc["phaseout_threshold"].get(status, ctc["phaseout_threshold"]["default"]))
    over = max(ZERO, agi - threshold)
    over = Decimal(math.ceil(over / 1000)) * 1000
    gross = rnd(c["child_and_dependent_credit_before_phaseout"])
    after = max(ZERO, gross - rnd(c["phaseout_reduction"]))
    credit = r["line_19"]
    lines: dict[str, Any] = {
        "1": agi, "3": agi, "4": kids, "5": rnd(ctc["per_child"] * kids), "6": others,
        "7": rnd(ctc["other_dependent_credit"] * others), "8": gross, "9": threshold, "10": over,
        "11": rnd(c["phaseout_reduction"]), "12": after, "13": max(ZERO, r["line_18"] - r["line_20"]), "14": credit}
    # Credit Limit Worksheet A: the tax less the foreign tax credit, the only other credit computed.
    skip = _disagrees(min(after, lines["13"]), credit, "Line 14")
    unused = after - credit
    if unused > 0 and kids:
        earned = max(ZERO, r["line_1z"] + sum((x["net_profit"] for x in (*r["schedule_c"], *r["schedule_f"])), ZERO)
                     + sum((x["self_employment"] for x in r["partnerships"]), ZERO)
                     - r["schedule_se"]["deduction_half"])
        cap = rnd(ctc["refundable_max_per_child"] * kids)
        smaller = min(unused, cap)
        above = max(ZERO, earned - rnd(ctc["refundable_earned_income_floor"]))
        share = rnd(above * ctc["refundable_rate"])
        lines |= {"16a": unused, "16b_children": kids, "16b": cap, "17": smaller, "18a": earned, "19": above,
                  "20": share, "27": min(smaller, share)}
        if kids >= 3 and share < smaller:
            skip = "With three or more children, Part II-B can raise the credit and ArcaTax does not compute it."
        skip = skip or _disagrees(min(smaller, share), r["line_28"], "Line 27")
    return Schedule("schedule_8812", _nonzero(lines), skip=skip)


def _schedule_eic(s: TaxReturnState, r: dict[str, Any]) -> Schedule:
    kids = [d for d in qualifying_children(s.profile, s.tax_year)[0] if d.has_valid_ssn][:3]
    lines: dict[str, Any] = {}
    for n, d in enumerate(kids, 1):
        lines |= {f"1_{n}": d.name, f"5_{n}": d.relationship, f"6_{n}": str(d.months_lived_with_you)}
        lines |= {f"3_{n}_{i}": digit for i, digit in enumerate(str(d.birth_year), 1)}
    skip = "" if len(kids) == r["eitc"]["children"] else "Its children do not match the credit on line 27a."
    return Schedule("schedule_eic", lines, skip=skip)


# Schedule C expense line for each expense ArcaTax collects. Car, meals and "other" are handled on their own.
C_EXPENSES = {
    "8": "advertising", "10": "commissions_and_fees", "11": "contract_labor", "12": "depletion",
    "13": "depreciation_and_179", "14": "employee_benefit_programs", "15": "insurance_other_than_health",
    "16a": "interest_mortgage", "16c": "interest_other", "17": "legal_and_professional", "18": "office_expense",
    "19": "pension_profit_sharing_employees", "20a": "rent_vehicles_equipment", "20b": "rent_other_property",
    "21": "repairs_and_maintenance", "22": "supplies", "23": "taxes_and_licenses", "24a": "travel",
    "25": "utilities", "26": "wages",
}


def _schedule_c(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> list[Schedule]:
    """One Schedule C per business. Sums keep their cents and are rounded once, as the IRS instructions say."""
    businesses = {b.id: b for b in s.schedule_c}
    out = []
    for n, row in enumerate(r["schedule_c"], 1):
        b = businesses.get(row["id"])
        nec = row["nec_receipts"]                  # 1099-NEC pay the engine added to this business
        lines: dict[str, Any] = {}
        skip = ""
        if b is None:
            lines = {k: row["net_profit"] for k in ("1", "3", "5", "7", "29", "31")}
        else:
            e = b.expenses
            receipts = b.gross_receipts + nec
            car = e.car_and_truck_actual + (standard_mileage(b, rules) if b.vehicle.use_standard_mileage else ZERO)
            meals = e.meals * rules["business"]["meals_deductible_pct"]
            expenses = sum((getattr(e, f) for f in C_EXPENSES.values()), ZERO) + car + meals + e.other
            gross_income = receipts - b.returns_and_allowances + b.other_income - b.cost_of_goods_sold
            lines = {"A": b.principal_activity, "C": b.name}
            lines |= _nonzero({
                "1": rnd(receipts), "2": rnd(b.returns_and_allowances),
                "3": rnd(receipts - b.returns_and_allowances), "4": rnd(b.cost_of_goods_sold),
                "5": rnd(receipts - b.returns_and_allowances - b.cost_of_goods_sold), "6": rnd(b.other_income),
                "7": rnd(gross_income), "9": rnd(car), "24b": rnd(meals), "27b": rnd(e.other),
                **{line: rnd(getattr(e, f)) for line, f in C_EXPENSES.items()},
                "28": rnd(expenses), "29": rnd(gross_income - expenses), "30": row["home_office"],
                "31": row["net_profit"], "48": rnd(e.other)})
            if e.other:
                lines |= {"other_name": "Other business expenses", "other_amount": rnd(e.other)}
            lines = {k: v for k, v in lines.items() if v != ""}
            skip = _disagrees(rnd(gross_income), row["gross_income"], "Line 7") or _disagrees(
                rnd(gross_income - expenses) - row["home_office"], row["net_profit"], "Line 31")
        out.append(Schedule("schedule_c", lines, suffix=f"_{n}" if len(r["schedule_c"]) > 1 else "", skip=skip))
    return out


# (short, long) box letters on Form 8949, by (reported to you, basis reported, digital asset), and the Schedule D
# line each box's total goes to. The position of a letter in its list is the checkbox's export value.
BOXES = {"short": "ABCGHI", "long": "DEFJKL"}
D_LINES = {"A": "1b", "G": "1b", "B": "2", "H": "2", "C": "3", "I": "3",
           "D": "8b", "J": "8b", "E": "9", "K": "9", "F": "10", "L": "10"}
ROWS_8949 = 11


def _direct(t: Form1099B) -> bool:
    """Reported with basis and nothing to adjust: it goes straight on Schedule D line 1a or 8a."""
    return t.reported_to_you and bool(t.basis_reported) and not t.wash_sale_loss_disallowed


def _sales(s: TaxReturnState) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]], int]:
    """Schedule D column totals by line, Form 8949 rows by box, and how many sales still need box 12 answered."""
    totals: dict[str, dict[str, Any]] = {}
    boxes: dict[str, list[dict[str, Any]]] = {}
    unknown = 0
    for t in (f for f in s.forms_1099 if isinstance(f, Form1099B)):
        if t.reported_to_you and t.basis_reported is None:
            unknown += 1
            continue
        d, e, g = rnd(t.proceeds), rnd(t.cost_basis), rnd(t.wash_sale_loss_disallowed)
        h = d - e + g
        if _direct(t):
            line = "1a" if t.term == "short" else "8a"
        else:
            kind = 2 if not t.reported_to_you else (0 if t.basis_reported else 1)
            if t.digital_asset:
                kind += 3
            box = BOXES[t.term][kind]
            line = D_LINES[box]
            acquired = "VARIOUS" if t.acquired_various or not t.date_acquired else f"{t.date_acquired:%m/%d/%Y}"
            row = {"a": t.description, "b": acquired, "c": f"{t.date_sold:%m/%d/%Y}" if t.date_sold else "",
                   "d": d, "e": e, "f": "W" if g else "", "g": g or "", "h": h}
            boxes.setdefault(box, []).append(row)
        cells = totals.setdefault(line, dict.fromkeys("degh", ZERO))
        for column, value in zip("degh", (d, e, g, h)):
            cells[column] += value
    h = s.home_sale
    sale = home_sale.compute(h, s.profile.filing_status.value) if h else None
    if sale and sale["reported"]:                                      # no Form 1099-B: box C or F
        x = sale["row"]
        d, e, g = x["proceeds"], x["basis"], x["adjustment"]
        box = BOXES[sale["term"]][2]
        boxes.setdefault(box, []).append({
            "a": "Main home", "b": f"{h.date_acquired:%m/%d/%Y}" if h.date_acquired else "",
            "c": f"{h.date_sold:%m/%d/%Y}" if h.date_sold else "", "d": d, "e": e, "f": x["code"], "g": g or "",
            "h": d - e + g})
        cells = totals.setdefault(D_LINES[box], dict.fromkeys("degh", ZERO))
        for column, value in zip("degh", (d, e, g, d - e + g)):
            cells[column] += value
    return totals, boxes, unknown


def _forms_8949(s: TaxReturnState) -> list[Schedule]:
    """One copy holds a page of short-term rows (one box) and a page of long-term rows (one box)."""
    _, boxes, unknown = _sales(s)
    pages: dict[str, list[tuple[str, list[dict[str, Any]]]]] = {"short": [], "long": []}
    for term, letters in BOXES.items():
        for box in letters:
            rows = boxes.get(box, [])
            pages[term] += [(box, rows[i:i + ROWS_8949]) for i in range(0, len(rows), ROWS_8949)]
    copies = max(len(pages["short"]), len(pages["long"]))
    out = []
    for n in range(copies):
        lines: dict[str, Any] = {}
        for page, term in ((1, "short"), (2, "long")):
            if n >= len(pages[term]):
                continue
            box, rows = pages[term][n]
            lines[f"box_{box}"] = f"/{BOXES[term].index(box) + 1}"
            for i, row in enumerate(rows, 1):
                lines |= {f"{page}_{c}_{i}": v for c, v in row.items() if v != ""}
            lines |= _nonzero({f"{page}_total_{c}": sum((row[c] or ZERO for row in rows), ZERO) for c in "degh"})
        out.append(Schedule("form_8949", lines, suffix=f"_{n + 1}" if copies > 1 else "",
                            skip="Some sales still need Form 1099-B box 12 answered." if unknown else ""))
    return out


def _schedule_d(s: TaxReturnState, r: dict[str, Any]) -> Schedule:
    """Sale totals from Form 8949, K-1 gains, capital gain distributions and carryovers."""
    d = r["schedule_d"]
    short_k1 = rnd(sum((k.box7_net_short_term_gain for k in s.k1_1120s), ZERO)
                   + sum((p["short_term"] for p in r["partnerships"]), ZERO)
                   + sum((t.box3_short_term_gain - t.box11c_short_term_loss_carryover for t in s.k1_1041), ZERO))
    long_k1 = rnd(sum((k.box8a_net_long_term_gain for k in s.k1_1120s), ZERO)
                  + sum((p["long_term"] for p in r["partnerships"]), ZERO)
                  + sum((t.box4a_long_term_gain - t.box11d_long_term_loss_carryover for t in s.k1_1041), ZERO))
    distributions = rnd(sum((f.box2a_capital_gain_distributions for f in s.forms_1099
                             if f.form_type == "1099-DIV"), ZERO))
    carried_short, carried_long = rnd(s.carryovers.short_term), rnd(s.carryovers.long_term)
    total = d["net_capital_gain_or_loss"]
    totals, _, unknown = _sales(s)
    sales = {f"{line}_{c}": v for line, cells in totals.items() for c, v in cells.items()
             if not (c == "g" and line in ("1a", "8a"))}
    short_sales = sum((totals[x]["h"] for x in ("1a", "1b", "2", "3") if x in totals), ZERO)
    long_sales = sum((totals[x]["h"] for x in ("8a", "8b", "9", "10") if x in totals), ZERO)
    sold_gain = (r.get("form_4797") or {}).get("long_term_capital_gain", ZERO)
    seven = short_sales + short_k1 - carried_short
    fifteen = long_sales + sold_gain + long_k1 + distributions - carried_long
    lines = sales | {"11": sold_gain, "5": short_k1, "6": carried_short, "7": seven, "12": long_k1,
                     "13": distributions, "14": carried_long, "15": fifteen, "16": seven + fifteen,
                     "18": d["line_18_rate_28_gain"], "19": d["line_19_unrecaptured_1250_gain"],
                     "21": -d["line_21_allowed_loss"]}
    count = sum(isinstance(f, Form1099B) for f in s.forms_1099)
    slack = ROUNDING + count
    skip = ""
    if abs(seven + fifteen - total) > slack:
        skip = _disagrees(seven + fifteen, total, "Line 16")
    if total < 0 and seven + fifteen >= 0 or total >= 0 and seven + fifteen < 0:
        skip = "Rounding changes the sign of line 16. Use the filing guide."
    if total >= 0 and abs(total - r["line_7"]) > slack:
        skip = _disagrees(total, r["line_7"], "Line 16")
    if unknown:
        skip = "Some sales still need Form 1099-B box 12 (was the cost basis reported to the IRS?) answered."
    return Schedule("schedule_d", _nonzero(lines), skip=skip)


E_EXPENSES = {
    "5": "advertising", "6": "auto_and_travel", "7": "cleaning_and_maintenance", "8": "commissions",
    "9": "insurance", "10": "legal_and_professional", "11": "management_fees", "12": "mortgage_interest",
    "13b": "other_interest", "14": "repairs", "15": "supplies", "16": "taxes", "17": "utilities",
    "18": "depreciation", "19": "other",
}


def _schedule_e(s: TaxReturnState, r: dict[str, Any]) -> Schedule:
    """Part I (up to three rental properties), Part II (partnership and S corporation K-1s) and line 41."""
    rows = {x["id"]: x for x in r["schedule_e"]["rentals"]}
    lines: dict[str, Any] = {}
    totals = dict.fromkeys(("23a", "23c", "23d", "23e", "24", "25"), ZERO)
    columns = []                                                        # Part I: one per property, then K-1 royalties
    for p in s.schedule_e:
        e, row = p.expenses, rows[p.id]
        expenses = sum((getattr(e, f) for f in E_EXPENSES.values()), ZERO)
        net = row["net"]
        loss = max(ZERO, max(ZERO, net) - row["allowed"])
        columns.append({"3": rnd(p.rents_received), "4": rnd(p.royalties_received), "20": rnd(expenses), "21": net,
                        "22": loss, **{line: rnd(getattr(e, f)) for line, f in E_EXPENSES.items()}})
    columns += [{"4": x["amount"], "21": x["amount"]} for x in r["schedule_e"]["k1_royalties"]]
    totals["23b"] = ZERO
    for col, cells in zip("ABC", columns):
        lines |= {f"{line}_{col}": v for line, v in _nonzero(cells).items()}
        for total, key in (("23a", "3"), ("23b", "4"), ("23c", "12"), ("23d", "18"), ("23e", "20")):
            totals[total] += cells.get(key, ZERO)
        totals["24"] += max(ZERO, cells["21"])
        totals["25"] += cells.get("22", ZERO)
    total = totals["24"] - totals["25"]
    expected = sum((x["allowed"] for x in rows.values()), ZERO) + sum((x["amount"] for x in r["schedule_e"]["k1_royalties"]), ZERO)
    skip = ""
    if columns:
        lines |= _nonzero(totals | {"26": total})
        skip = _disagrees(total, expected, "Line 26")
    if len(columns) > 3:
        skip = "There are more than three rental and royalty entries. Use the filing guide."
    part_2, total_2, skip_2 = _schedule_e_part_2(s, r)
    lines |= part_2
    part_3, total_3, skip_3 = _schedule_e_part_3(s, r)
    lines |= part_3
    total_2 += total_3
    skip_2 = skip_2 or skip_3
    if part_2 or part_3 or columns:
        lines |= _nonzero({"41": total + total_2})
    skip = skip or skip_2 or _disagrees(
        total + total_2, r["schedule_e"]["nonpassive_total"] + r["schedule_e"]["passive_allowed"], "Line 41")
    return Schedule("schedule_e", lines, skip=skip)


def _schedule_e_part_2(s: TaxReturnState, r: dict[str, Any]) -> tuple[dict[str, Any], Decimal, str]:
    """Lines 28 to 32. Each passive activity has its own row; an entity's nonpassive amounts share one."""
    entities = {"1120s": (s.k1_1120s, "S"), "1065": (s.k1_1065, "P")}
    grouped: dict[tuple, list[dict[str, Any]]] = {}
    for item in r["schedule_e"]["pass_through"]:
        key = item["source"], item["index"], item["part"] if item["passive"] else ""
        grouped.setdefault(key, []).append(item)
    lines: dict[str, Any] = {}
    totals = dict.fromkeys("ghijk", ZERO)
    n = 0
    for (source, index, _), items in grouped.items():
        amounts = [x["allowed"] for x in items if x["part"] != "section_179"]
        expensed = -sum((x["allowed"] for x in items if x["part"] == "section_179"), ZERO)     # column (j)
        gain, loss = max(ZERO, sum(amounts, ZERO)), max(ZERO, -sum(amounts, ZERO))
        if not gain and not loss and not expensed:
            continue                      # a passive loss suspended in full has nothing to report here
        entity, kind = entities[source]
        columns = ("h", "g") if items[0]["passive"] else ("k", "i")
        cells = dict(zip(columns, (gain, loss)))
        if expensed:
            cells["j"] = expensed
        for c, v in cells.items():
            totals[c] += v
        row = "ABCD"[n] if n < 4 else ""
        n += 1
        if row:
            lines |= {f"28_name_{row}": entity[index].label, f"28_type_{row}": kind}
            lines |= _nonzero({f"28{c}_{row}": v for c, v in cells.items()})
    g, h, i, j, k = (totals[c] for c in "ghijk")
    lines |= _nonzero({"29h": h, "29k": k, "29g": g, "29i": i, "29j": j, "30": h + k, "31": g + i + j,
                       "32": h + k - g - i - j})
    skip = "There are more K-1 activities than Part II has rows. Use the filing guide." if n > 4 else ""
    return lines, h + k - g - i - j, skip


def _schedule_e_part_3(s: TaxReturnState, r: dict[str, Any]) -> tuple[dict[str, Any], Decimal, str]:
    """Lines 33 to 37, estates and trusts. Only income gets here; a loss stays in the trust until its final year."""
    lines: dict[str, Any] = {}
    passive = other = ZERO
    rows = r["schedule_e"]["trusts"]
    for row, x in zip("AB", rows):
        lines[f"33_name_{row}"] = s.k1_1041[x["index"]].label
        lines |= _nonzero({f"33d_{row}": x["passive"], f"33f_{row}": x["other"]})
    for x in rows:
        passive += x["passive"]
        other += x["other"]
    lines |= _nonzero({"34ad": passive, "34af": other, "35": passive + other, "37": passive + other})
    skip = "There are more estates and trusts than Part III has rows." if len(rows) > 2 else ""
    return lines, passive + other, skip


def _form_4797(r: dict[str, Any]) -> Schedule:
    """Parts I to III. Part III holds four gains with depreciation to recapture; Parts I and II four rows each."""
    f = r["form_4797"]
    held_short = [p for p in f["properties"] if p["one_year"]]
    recaptured = [p for p in f["properties"] if not p["one_year"] and p["gain"] > 0]
    losses = [p for p in f["properties"] if not p["one_year"] and p["gain"] <= 0]
    lines: dict[str, Any] = {}

    def day(iso: str) -> str:
        return f"{date.fromisoformat(iso):%m/%d/%y}"

    def rows(prefix: str, sales: list[dict[str, Any]]) -> Decimal:
        total = ZERO
        for n, p in enumerate(sales[:4], 1):
            gain = rnd(p["gross"] + p["depreciation"] - p["cost"])
            total += gain
            lines.update(_nonzero({f"{prefix}a_{n}": p["description"], f"{prefix}b_{n}": day(p["acquired"]),
                                   f"{prefix}c_{n}": day(p["sold_on"]), f"{prefix}d_{n}": rnd(p["gross"]),
                                   f"{prefix}e_{n}": rnd(p["depreciation"]), f"{prefix}f_{n}": rnd(p["cost"]),
                                   f"{prefix}g_{n}": gain}))
        return total

    total_gain = total_ordinary = ZERO
    for col, p in zip("ABCD", recaptured):
        gain, ordinary = rnd(p["gross"] + p["depreciation"] - p["cost"]), rnd(p["ordinary"])
        total_gain += gain
        total_ordinary += ordinary
        cells = {"21a": p["description"], "21b": day(p["acquired"]), "21c": day(p["sold_on"]), "22": rnd(p["gross"]),
                 "23": rnd(p["cost"]), "24": rnd(p["depreciation"]), "25": rnd(p["cost"] - p["depreciation"]), "26": gain}
        if p["section"] == "1245":
            cells |= {"27a": rnd(p["depreciation"]), "27b": ordinary}
        else:
            cells |= {"28a": ordinary, "28b": ordinary, "28g": ordinary}
        lines |= _nonzero({f"{k}_{col}": v for k, v in cells.items()})
    six = total_gain - total_ordinary
    eight = rows("2", losses) + six
    lines |= _nonzero({"32": total_gain, "33": total_ordinary, "34": six, "6": six, "8": eight})
    short = rows("11", held_short)
    nine = rnd(f["lookback"])
    ordinary = short + total_ordinary
    capital = ZERO
    if eight <= 0:
        lines |= _nonzero({"12": -eight})
        ordinary += eight
    else:
        capital = eight - nine
        if nine:
            lines |= _nonzero({"9": nine, "10": max(ZERO, capital), "13": nine})
            ordinary += nine
    lines |= _nonzero({"14": total_ordinary, "19": ordinary, "20b": ordinary})
    skip = (_disagrees(ordinary, f["ordinary"], "the ordinary gain on Schedule 1 line 4")
            or _disagrees(capital, f["long_term_capital_gain"], "the gain on Schedule D line 11"))
    if max(len(held_short), len(recaptured), len(losses)) > 4:
        skip = "There are more sales than the form has rows. Use the filing guide."
    return Schedule("form_4797", lines, skip=skip)


FARM_EXPENSES = {"10": "car_and_truck", "11": "chemicals", "12": "conservation", "13": "custom_hire",
                 "14": "depreciation_and_179", "15": "employee_benefits", "16": "feed", "17": "fertilizers_and_lime",
                 "18": "freight_and_trucking", "19": "gasoline_fuel_oil", "20": "insurance", "21a": "mortgage_interest",
                 "21b": "vehicle_loan_interest", "21c": "other_interest", "22": "labor_hired", "23": "pension_plans",
                 "24a": "rent_vehicles_equipment", "24b": "rent_land_animals", "25": "repairs",
                 "26": "seeds_and_plants", "27": "storage", "28": "supplies", "29": "taxes", "30": "utilities",
                 "31": "veterinary", "32a": "other"}


def _forms_schedule_f(s: TaxReturnState, r: dict[str, Any]) -> list[Schedule]:
    """Parts I and II, one per farm, with the depreciation the engine worked out."""
    books = asset_books.apply(s)[0]
    out = []
    for n, (farm, row) in enumerate(zip(books.schedule_f, r["schedule_f"]), 1):
        e = farm.expenses
        income = {"1a": farm.livestock_resale_sales, "1b": farm.livestock_resale_cost,
                  "1c": farm.livestock_resale_sales - farm.livestock_resale_cost, "2": farm.raised_sales,
                  "3b": farm.cooperative_distributions, "4b": farm.program_payments, "5a": farm.ccc_loans,
                  "6b": farm.crop_insurance, "7": farm.custom_hire_income, "8": farm.other_income}
        lines: dict[str, Any] = {k: rnd(v) for k, v in income.items()}
        lines |= {k: rnd(getattr(e, f)) for k, f in FARM_EXPENSES.items()}
        lines |= {"A": farm.principal_activity or farm.name, "9": row["gross_income"], "33": row["expenses"],
                  "34": row["net_profit"]}
        if e.other:
            lines["32a_type"] = "Other farm expenses"
        total = sum((getattr(e, f) for f in type(e).model_fields), ZERO)
        out.append(Schedule("schedule_f", _nonzero(lines), suffix=f"_{n}" if len(books.schedule_f) > 1 else "",
                            skip=_disagrees(rnd(farm.gross_income - total), row["net_profit"], "the farm profit")))
    return out


def _form_2441(r: dict[str, Any]) -> Schedule:
    """Parts II and III. The care providers in Part I are left to the filer."""
    f = r["form_2441"]
    lines = _nonzero(dict(f["lines"]))
    if "8" in lines:
        lines["8"] = f"{lines['8']:.2f}"[2:]          # the form preprints the decimal point
    skip = ""
    if "3" in lines or "31" in lines:
        used = f["lines"].get("25", ZERO)          # benefits already excluded are not listed again in column (d)
        for n, person in enumerate(f["persons"][:3], 1):
            paid = rnd(person["expenses"])
            covered = min(paid, used)
            used -= covered
            first, _, last = person["name"].strip().partition(" ")
            lines |= _nonzero({f"2_first_{n}": first, f"2_last_{n}": last, f"2_cost_{n}": paid - covered})
        if len(f["persons"]) > 3:
            skip = "There are more than three qualifying people. Use the filing guide."
    return Schedule("form_2441", lines, skip=skip)


def _forms_7203(s: TaxReturnState, r: dict[str, Any]) -> list[Schedule]:
    """One Form 7203 per S corporation that had a loss or distribution: stock basis only."""
    out = []
    for f in r["form_7203"]:
        lines = _nonzero({k: v for k, v in f.items() if k not in ("index", "other_losses")})
        lines["A"] = s.k1_1120s[f["index"]].label
        if f["35a"]:
            lines |= _nonzero({"47a": f["35a"], "47c": f["35c"], "47e": f["35e"]})
        skip = ""
        if f["other_losses"]:
            skip = ("It has a rental or capital loss, which ArcaTax does not limit by stock basis. Use the filing "
                    "guide and the instructions for Form 7203.")
        suffix = f"_{len(out) + 1}" if len(r["form_7203"]) > 1 else ""
        out.append(Schedule("form_7203", lines, suffix=suffix, skip=skip))
    return out


def _forms_4562(s: TaxReturnState, r: dict[str, Any], notes: list[str]) -> list[Schedule]:
    """One Form 4562 for each business or rental with an asset list. ``s`` already carries the computed lines."""
    detail = r.get("depreciation") or {}
    if not detail:
        return []
    table = depreciation.rules(s.tax_year)
    activities = [("Schedule C", n, b, b.expenses.depreciation_and_179) for n, b in enumerate(s.schedule_c, 1)]
    activities += [("Schedule F", n, b, b.expenses.depreciation_and_179) for n, b in enumerate(s.schedule_f, 1)]
    activities += [("Schedule E rental", n, p, p.expenses.depreciation) for n, p in enumerate(s.schedule_e, 1)]
    with_179 = sum(bool(d["carryover_in"]) or any(a["elected_179"] for a in d["assets"]) for d in detail.values())
    out = []
    for kind, n, activity, total in activities:
        if activity.id not in detail:
            continue
        info = detail[activity.id]
        out.append(_form_4562(info, table["section_179"], f"{kind} {n}", total, with_179))
        out[-1].suffix = f"_{kind.split()[1]}{n}" if len(detail) > 1 else ""
        if any(a["category"] in depreciation.VEHICLES for a in info["assets"]):
            notes.append("Form 4562: answer the vehicle questions (lines 24a, 24b and Section B) yourself.")
    return out


def _form_4562(info: dict[str, Any], limits: dict[str, Any], activity: str, total: Decimal, with_179: int,
               pass_through: bool = False) -> Schedule:
    """``pass_through``: a partnership or S corporation leaves line 12 out of line 22 (it goes on Schedule K)."""
    assets = info["assets"]
    lines: dict[str, Any] = {"activity": activity}
    skip = ""
    listed = [a for a in assets if a["category"] in depreciation.VEHICLES]
    other = [a for a in assets if a["category"] not in depreciation.VEHICLES]
    buildings = depreciation.BUILDINGS
    if any(a["not_computed"] for a in assets):
        skip = "An asset has no depreciation figure yet (see the warnings)."

    # Part V: vehicles
    over, under = [a for a in listed if a["business_use_pct"] > 50], [a for a in listed if a["business_use_pct"] <= 50]
    if len(over) > 3 or len(under) > 3:
        skip = "More vehicles than the form has rows for."
    bonus_listed = sum((a["bonus"] for a in over), ZERO)
    for part, group in (("26", over[:3]), ("27", under[:3])):
        for i, a in enumerate(group, 1):
            cells = {"a": "Vehicle", "b": date.fromisoformat(a["placed_in_service"]).strftime("%m/%d/%y"),
                     "c": f"{a['business_use_pct']:f}", "d": a["cost"], "e": a["basis"], "f": "5",
                     "g": f"{a['method']}/{a['convention']}" if part == "26" else a["convention"],
                     "h": a["macrs"]}
            if part == "26":
                cells["i"] = a["section_179"]
            lines |= {f"{part}{i}{c}": v for c, v in cells.items()}
    line_28 = bonus_listed + sum((a["macrs"] for a in listed), ZERO)
    line_29 = sum((a["section_179"] for a in over), ZERO)
    lines |= {"25": bonus_listed, "28": line_28, "29": line_29, "21": line_28}

    # Part I: Section 179
    elected = [a for a in assets if a["elected_179"]]
    line_12 = sum((a["section_179"] for a in assets), ZERO) + info["carryover_used"]
    if elected or info["carryover_in"]:
        if with_179 > 1:
            skip = "Section 179 in more than one activity: its limits are shared, so fill Part I by hand."
        non_vehicle = [a for a in elected if a["category"] not in depreciation.VEHICLES]
        if len(non_vehicle) > 2:
            skip = "More than two Section 179 items: line 6 has two rows, so attach your own list."
        cost = sum((a["basis"] for a in assets if a["new"] and a["category"] not in buildings), ZERO)
        reduction = max(ZERO, cost - limits["phase_out_start"])
        limit = max(ZERO, limits["limit"] - reduction)
        line_8 = sum((a["elected_179"] for a in assets), ZERO)
        for i, a in enumerate(non_vehicle[:2], 1):
            lines |= {f"6{i}a": "Equipment", f"6{i}b": a["basis"], f"6{i}c": a["elected_179"]}
        lines |= {"1": Decimal(limits["limit"]), "2": cost, "3": Decimal(limits["phase_out_start"]), "4": reduction,
                  "5": limit, "7": sum((a["elected_179"] for a in elected if a in listed), ZERO), "8": line_8,
                  "9": min(limit, line_8), "10": rnd(info["carryover_in"]),
                  "11": min(limit, rnd(info.get("business_income", ZERO))), "12": line_12, "13": rnd(info["carried"])}

    # Parts II and III: everything that is not a vehicle
    line_14 = sum((a["bonus"] for a in other), ZERO)
    line_17 = sum((a["macrs"] for a in other if not a["new"]), ZERO)
    lines |= {"14": line_14, "17": line_17}
    line_19 = ZERO
    classes: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for a in other:
        if a["new"] and a["category"] not in buildings and a["macrs"]:
            code = {5: "19b", 7: "19c", 15: "19e"}[a["recovery_period"]]
            classes.setdefault((code, a["convention"], a["method"]), []).append(a)
    for (code, convention, method), group in classes.items():
        if f"{code}g" in lines:
            skip = f"Line {code} would need two rows (two conventions)."
        amount = sum((a["macrs"] for a in group), ZERO)
        line_19 += amount
        lines |= {f"{code}c": sum((a["basis"] - a["section_179"] - a["bonus"] for a in group), ZERO),
                  f"{code}d": str(group[0]["recovery_period"]), f"{code}e": convention, f"{code}f": method,
                  f"{code}g": amount}
    for code, category in (("19i", "residential_building"), ("19j", "commercial_building")):
        group = [a for a in other if a["new"] and a["category"] == category]
        if len(group) > 2:
            skip = f"More buildings than line {code} has rows for."
        for i, a in enumerate(group[:2], 1):
            line_19 += a["macrs"]
            lines |= {f"{code}{i}b": date.fromisoformat(a["placed_in_service"]).strftime("%m/%Y"), f"{code}{i}c": a["basis"],
                      f"{code}{i}g": a["macrs"]}
    lines["22"] = (ZERO if pass_through else line_12) + line_14 + line_17 + line_19 + line_28
    skip = skip or _disagrees(lines["22"], total, "the depreciation on the schedule")
    return Schedule("form_4562", _nonzero(lines), skip=skip)


def _form_8995(r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    """The simplified computation, for taxable income at or below the threshold."""
    f, q = r["form_8995"], rules["qbi"]
    businesses = f["all_businesses"]
    lines: dict[str, Any] = {}
    for row, b in zip(("i", "ii", "iii", "iv", "v"), businesses):
        lines |= {f"1{row}_a": b["business"], f"1{row}_c": b["qbi"]}
    total = sum((b["qbi"] for b in businesses), ZERO)
    component = rnd(max(ZERO, total) * q["rate"])
    reit = f["reit_dividends"]
    reit_part = f["reit_ptp_component"]
    taxable, gain = f["taxable_income_before_qbi"], f["capital_gain"]
    after_gain = max(ZERO, taxable - gain)
    cap = rnd(after_gain * q["rate"])
    before = component + reit_part
    smaller = min(before, cap)
    deduction = r["line_13b"]
    minimum = deduction if deduction > smaller + ROUNDING else ZERO
    lines |= {"2": total, "4": max(ZERO, total), "5": component, "6": reit, "8": max(ZERO, reit), "9": reit_part,
              "10": before, "11": taxable, "12": gain, "13": after_gain, "14": cap, "15": smaller,
              "16": minimum, "17": deduction, "18": max(ZERO, -total)}
    skip = _disagrees(max(smaller, minimum), deduction, "Line 17")
    if len(businesses) > 5:
        skip = "There are more than five businesses. Use the filing guide."
    return Schedule("form_8995", _nonzero(lines), skip=skip)


def _form_8995a(r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    """Above the threshold: Parts I to IV for up to three profitable businesses."""
    f, q = r["form_8995"], rules["qbi"]
    businesses, pct = f["businesses"], f["phase_in_pct"]
    taxable, gain = f["taxable_income_before_qbi"], f["capital_gain"]
    lines: dict[str, Any] = {}
    components = ZERO
    for col, b in zip("ABC", businesses):
        wages, ubia = b["wages"], b["ubia"]
        three = b["tentative_20pct"]
        five, six = rnd(wages * q["wage_limit_pct"]), rnd(wages * q["wage_ubia_limit_wage_pct"])
        eight = rnd(ubia * q["wage_ubia_limit_ubia_pct"])
        ten = max(five, six + eight)
        eleven = min(three, ten)
        cells = {"name": b["business"], "2": b["qbi"], "3": three, "4": wages, "5": five, "6": six, "7": ubia,
                 "8": eight, "9": six + eight, "10": ten, "11": eleven}
        twelve = ZERO
        if 0 < pct < 1 and ten < three:
            reduction = rnd((three - ten) * pct)
            twelve = three - reduction
            cells |= {"17": three, "18": ten, "19": three - ten, "25": reduction, "26": twelve, "12": twelve}
            lines |= {"20": taxable, "21": f["threshold"], "22": taxable - f["threshold"],          # one per return
                      "23": f["phase_in_range"], "24": f"{pct * 100:.2f}"}
        thirteen = max(eleven, twelve)
        cells |= {"13": thirteen, "15": thirteen}
        components += thirteen
        lines |= {f"{k}_{col}": v for k, v in _nonzero(cells).items()}
    reit, reit_part = f["reit_dividends"], f["reit_ptp_component"]
    after_gain = max(ZERO, taxable - gain)
    cap = rnd(after_gain * q["rate"])
    before = components + reit_part
    smaller = min(before, cap)
    deduction = r["line_13b"]
    minimum = deduction if deduction > smaller + ROUNDING else ZERO
    lines |= _nonzero({"16": components, "27": components, "28": reit, "30": max(ZERO, reit), "31": reit_part,
                       "32": before, "33": taxable, "34": gain, "35": after_gain, "36": cap, "37": smaller,
                       "39": smaller, "40": minimum, "41": deduction})
    skip = _disagrees(max(smaller, minimum), deduction, "Line 41")
    if any(b["qbi"] < 0 for b in f["all_businesses"]):
        skip = "A business has a loss, which needs Schedule C (Form 8995-A). Use the filing guide."
    if pct > 0 and any(b["sstb"] for b in f["all_businesses"]):
        skip = "A specified service business needs Schedule A (Form 8995-A). Use the filing guide."
    if len(businesses) > 3:
        skip = "There are more than three businesses. Use the filing guide."
    return Schedule("form_8995a", lines, skip=skip)


def _forms_5329(r: dict[str, Any]) -> list[Schedule]:
    """Part I, one form for each person who claimed an exception."""
    rows = r["form_5329"]
    return [Schedule("form_5329", _nonzero({k: v for k, v in f.items() if k != "owner"}),
                     suffix=f"_{f['owner']}" if len(rows) > 1 else "") for f in rows]


def _form_8962(r: dict[str, Any]) -> Schedule:
    lines = _nonzero(dict(r["form_8962"]["lines"]))
    lines["5"] = str(r["form_8962"]["lines"]["5"])
    if "7" in lines:
        lines["7"] = f"{lines['7']:.4f}"
    return Schedule("form_8962", lines)


def _forms_8863(r: dict[str, Any]) -> list[Schedule]:
    """Parts I and II on the first copy, one student per page 2. Extra students get extra copies of page 2."""
    f = r["form_8863"]
    totals = _nonzero(dict(f["lines"]))
    for line in ("6", "17"):
        if line in totals:
            whole, _, digits = f"{totals[line]:.3f}".partition(".")
            totals[line], totals[f"{line}_digits"] = whole, digits
    out = []
    for n, student in enumerate(f["students"]):
        lines = (totals if n == 0 else {}) | _nonzero(dict(student))
        lines["20"] = lines.pop("name")
        suffix = f"_{n + 1}" if len(f["students"]) > 1 else ""
        out.append(Schedule("form_8863", lines, suffix=suffix))
    return out


def _form_8880(r: dict[str, Any]) -> Schedule:
    lines = _nonzero(dict(r["form_8880"]["lines"]))
    lines["9"] = f"{lines['9']:.1f}"[2:]                   # the form preprints "x0."
    return Schedule("form_8880", lines)


def _form_8582(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any]) -> Schedule:
    """Parts I to V. The allocation worksheets in Parts VI to VIII and prior-year losses are left to the filer."""
    f, pal = r["form_8582"], rules["passive_activity"]
    lines: dict[str, Any] = {}
    sums = {}
    names = {"rental": [x.property_description for x in s.schedule_e], "1120s": [k.label for k in s.k1_1120s],
             "1065": [k.label for k in s.k1_1065], "1041": [t.label for t in s.k1_1041]}
    for part, active, size in (("IV", True, 5), ("V", False, 5)):
        rows = [a for a in f["activities"] if a["active"] is active]
        gain = sum((max(ZERO, a["net"]) for a in rows), ZERO)
        loss = sum((max(ZERO, -a["net"]) for a in rows), ZERO)
        sums[part] = gain, loss, len(rows) > size
        for n, a in enumerate(rows[:size], 1):
            g, l = max(ZERO, a["net"]), max(ZERO, -a["net"])
            lines |= {f"{part}_name_{n}": names[a["source"]][a["index"]] + (f" ({a['part']})" if a["part"] else "")} | {f"{part}_{c}_{n}": v for c, v in
                                                        (("a", g), ("b", l), ("d", g), ("e", l)) if v}
        lines |= _nonzero({f"{part}_a_total": gain, f"{part}_b_total": loss})
    (gain1, loss1, many1), (gain2, loss2, many2) = sums["IV"], sums["V"]
    d1, d2 = gain1 - loss1, gain2 - loss2
    total = d1 + d2
    lines |= _nonzero({"1a": gain1, "1b": loss1, "1d": d1, "2a": gain2, "2b": loss2, "2d": d2, "3": total})
    allowance = ZERO
    mfs = s.profile.filing_status.value == "mfs"
    if d1 < 0 and total < 0:
        top = rnd(pal["mfs_allowance"] if mfs else pal["rental_allowance"])
        start = rnd(pal["phaseout_start_magi"] + top / pal["phaseout_rate"])
        room = max(ZERO, start - f["magi"])
        allowance = min(top, rnd(room * pal["phaseout_rate"]))
        smaller = min(-d1, -total)
        lines |= {"4": smaller, "5": start, "6": max(ZERO, f["magi"]), "7": room, "8": allowance,
                  "9": min(smaller, allowance)}
        allowance = lines["9"]
    lines |= _nonzero({"10": gain1 + gain2, "11": allowance + gain1 + gain2})
    skip = _disagrees(loss1 + loss2 - (allowance + gain1 + gain2), f["suspended"], "Its suspended loss")
    if many1 or many2:
        skip = "There are more passive activities than the form has rows. Use the filing guide."
    if mfs:
        skip = "Married filing separately has its own rules on this form. Use the filing guide."
    return Schedule("form_8582", lines, skip=skip)


def schedules(s: TaxReturnState, r: dict[str, Any], rules: dict[str, Any] | None = None) -> tuple[list[Schedule], list[str]]:
    """The schedules this return needs, each with its line values, and notes on what to finish by hand."""
    rules = rules or load_rules(s.tax_year)
    s = asset_books.apply(s)[0]
    notes: list[str] = []
    out: list[Schedule] = []
    if r["deduction_method"] == "itemized":
        out.append(_schedule_a(s, r, rules))
        notes.append("Schedule A: check that mortgage interest without a Form 1098 is on line 8b, not 8a, tick the "
                     "line 5a box if you used sales tax, and attach Form 8283 if noncash gifts are over $500.")
    if r["line_8"] or r["line_10"] or r["schedule_c"] or r["schedule_f"]:
        out.append(_schedule_1(s, r, notes))
    if r["line_17"] or r["line_23"]:
        out.append(_schedule_2(r, notes))
    if r["line_20"] or r["line_31"]:
        out.append(_schedule_3(r))
    out += [_schedule_se(s, r, owner, d, rules) for owner, d in r["schedule_se"]["by_person"].items() if d["se_tax"]]
    d = r["schedule_d"]
    if r.get("form_4797"):
        out.append(_form_4797(r))
        notes.append("Form 4797: enter your name and number, and answer line 1a for any Form 1099-S.")
    other_gains = (r.get("form_4797") or s.k1_1120s or s.k1_1065 or s.k1_1041 or s.carryovers.short_term
                   or s.carryovers.long_term)
    if (r.get("home_sale") or {}).get("reported") or any(f.form_type == "1099-B" for f in s.forms_1099) or (
            other_gains and (d["net_short_term"] or d["net_long_term"])):
        out.append(_schedule_d(s, r))
        out += _forms_8949(s)
    if any(x.form == "schedule_d" and not x.skip for x in out):
        notes.append("Schedule D: answer the fund disposal question at the top and the yes or no boxes on page 2.")
    if s.schedule_e or r["schedule_e"]["pass_through"] or r["schedule_e"]["k1_royalties"] or r["schedule_e"]["trusts"]:
        out.append(_schedule_e(s, r))
    if any(x.form == "schedule_e" and not x.skip for x in out):
        notes += [f"Schedule E property {col} is '{p.property_description}': add its address, type and days, and "
                  "answer the 1099 questions." for col, p in zip("ABC", s.schedule_e)]
        if r["schedule_e"]["pass_through"]:
            notes.append("Schedule E Part II: enter each entity's legal name and employer identification number, "
                         "tick columns (c), (e) and (f) where they apply, and answer the question on line 27.")
    out += _forms_schedule_f(s, r)
    if s.schedule_f:
        notes.append("Schedule F: tick the accounting method, material participation and Form 1099 questions, and "
                     "choose the activity code.")
    out.extend(_forms_4562(s, r, notes))
    qbi = r.get("form_8995")
    if qbi and r["line_13b"]:
        above = qbi["taxable_income_before_qbi"] > qbi["threshold"]
        out.append(_form_8995a(r, rules) if above else _form_8995(r, rules))
        notes.append("Form 8995 or 8995-A: add your identifying number and each business's, any loss carried "
                     "forward from last year, and check each business name.")
    out += _forms_5329(r)
    if r["form_5329"]:
        notes.append("Form 5329: add the social security number, and check that each exception number is right.")
    if r["form_8962"]["lines"]:
        out.append(_form_8962(r))
        notes.append("Form 8962: tick the state box on line 4, and answer lines 6, 9 and 10.")
    if r["form_8863"]["lines"]:
        out += _forms_8863(r)
        notes.append("Form 8863: for each student add the social security number and school details, and answer lines "
                     "23 to 26. Tick the line 7 box if the refundable part was left out because of age. Of any extra "
                     "copy, attach only page 2.")
    if r["form_8880"]["lines"]:
        out.append(_form_8880(r))
    out += _forms_7203(s, r)
    if any(x.form == "form_7203" and not x.skip for x in out):
        notes.append("Form 7203: add your identifying number, the corporation's employer identification number, "
                     "items C to E, any loss carried over from last year, and Part II if you lent it money.")
    if r["form_2441"]["lines"]:
        out.append(_form_2441(r))
    if any(x.form == "form_2441" and not x.skip for x in out):
        notes.append("Form 2441: enter each care provider in Part I and the social security numbers in line 2, "
                     "and tick the boxes that apply.")
    if r["form_8582"]["suspended"]:
        out.append(_form_8582(s, r, rules))
    if any(x.form == "form_8582" and not x.skip for x in out):
        notes.append("Form 8582: complete Parts VI to VIII, and add any losses carried over from earlier years, "
                     "which ArcaTax does not track.")
    out += _schedule_c(s, r, rules)
    if any(x.form == "schedule_c" and not x.skip for x in out):
        notes.append("Schedule C: check the accounting method, material participation, 1099 and at-risk boxes, "
                     "and complete Part III (cost of goods sold) and Part IV (vehicle) if they apply.")
    if r["line_13a"]:
        out.append(_schedule_1a(s, r, rules))
        if r["line_13a"] - r["schedule_1a"]["senior"]:
            notes.append("Schedule 1-A: add each employer's name and EIN on lines 4 and 16, and each vehicle's "
                         "identification number, interest and yes or no boxes on line 28.")
    if r["line_2b"] > 1500 or r["line_3b"] > 1500:
        out.append(_schedule_b(s, r))
    if s.profile.dependents and (r["line_19"] or r["line_28"]):
        out.append(_schedule_8812(s, r, rules))
    if any(x.form == "schedule_b" and not x.skip for x in out):
        notes.append("Schedule B Part III: answer the foreign account and foreign trust questions yourself.")
    if r["eitc"]["children"]:
        out.append(_schedule_eic(s, r))
    if any(x.form == "schedule_eic" and not x.skip for x in out):
        notes.append("Schedule EIC: add each child's last name and Social Security number. For a child aged 19 or "
                     "older, also check the yes or no boxes on lines 4a and 4b.")
    if any(x.form == "schedule_8812" and not x.skip for x in out):
        notes.append("Schedule 8812: check the yes or no boxes on lines 12, 19 and 20.")
    out += [_form_8889(s, f, rules) for f in r["form_8889"]]
    if r["form_8959"]["total"] or r["form_8959"]["withheld_credit"]:
        out.append(_form_8959(s, r, rules))
    if r["form_8960"]["niit"]:
        out.append(_form_8960(r, rules))
    if any(x.form == "form_8889" and not x.skip for x in out):
        notes.append("Form 8889 line 1: check the self-only or family coverage box.")
    return out, notes


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def field_map(year: int) -> dict[str, dict[str, dict[str, str]]]:
    forms: dict[str, Any] = {}          # split over files: each must stay under the plugin directory's 256 KB
    for path in sorted(field_map_path(year).parent.glob("pdf_fields_1040_*.json")):
        forms |= json.loads(path.read_text(encoding="utf-8"))["forms"]
    return forms


# Forms the IRS keeps in use across years, by the revision ArcaTax checked them against.
REVISIONS = {"form_7203": 2022, "form_1125a": 2024, "form_8825": 2025}


def blank_path(form: str, year: int) -> Path:
    return templates_dir() / f"{FORMS[form][1]}_{year}.pdf"


def printed_year(form: str, pdf: Path) -> int | None:
    try:
        pages = PdfReader(str(pdf)).pages
        text = " ".join(pages[0].extract_text().split())
        if "The draft you are looking for" in text:              # IRS drafts carry a cover sheet
            text = " ".join(pages[1].extract_text().split())
    except Exception:   # damaged or not a PDF
        return None
    m = re.search(FORMS[form][2], text)
    return int(m.group(1)) if m else None


# Forms whose final revision for the year the IRS has not posted: fill its draft, which is marked not for filing.
DRAFT_OK = {"form_1040x", "schedule_d_1065", "form_4562", "form_4797", "form_8949", "form_8995", "form_8995a", "schedule_a"}


def draft_path(form: str, year: int) -> Path:
    return templates_dir() / f"{FORMS[form][1]}_{year}_draft.pdf"


def _blank(form: str, year: int, download: bool) -> Path | str:
    """The blank form for this year, or the reason there is none. Downloads from irs.gov only when allowed."""
    name, stem, _ = FORMS[form]
    dest = blank_path(form, year)
    edition = REVISIONS.get(form, year)
    if dest.exists() and printed_year(form, dest) == edition:
        return dest
    draft = draft_path(form, year)
    if download:
        reason = _download(form, f"https://www.irs.gov/pub/irs-pdf/{stem}.pdf", dest, edition, year)
        if not reason:
            return dest
        if form not in DRAFT_OK:
            return reason
        if not _download(form, f"https://www.irs.gov/pub/irs-dft/{stem}--dft.pdf", draft, edition, year):
            return draft
    if form in DRAFT_OK and draft.exists() and printed_year(form, draft) == edition:
        return draft
    if download:
        return reason
    return f"The blank {year} {name} is not on this computer. With your OK, ArcaTax downloads it from irs.gov."


def _download(form: str, url: str, dest: Path, edition: int, year: int) -> str:
    name = FORMS[form][0]
    req = urllib.request.Request(url, headers={"User-Agent": "arcatax/0.1 (open-source local tax tool)"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (fixed https irs.gov address)
            data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    except OSError as exc:
        return f"irs.gov could not be reached for {name} ({type(exc).__name__})."
    if len(data) > MAX_DOWNLOAD_BYTES or not data.startswith(b"%PDF"):
        return f"irs.gov did not return {name} (unexpected file)."
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".pdf.part")
    tmp.write_bytes(data)
    if printed_year(form, tmp) != edition:
        tmp.unlink()
        return f"irs.gov did not return the {year} {name}."
    tmp.replace(dest)
    return ""


def _write(template: Path, fmap: dict[str, dict[str, str]], lines: dict[str, Any], out_path: Path) -> str:
    """Fill one form. Returns "" on success, or why nothing was written."""
    reader = PdfReader(str(template))
    fields = reader.get_fields() or {}
    found = field_descriptions(reader, fields)
    values: dict[str, str] = {}
    for line, v in lines.items():
        f = fmap.get(line)
        if f is None or f["field"] not in fields or found[f["field"]] != f["description"]:
            return f"The IRS changed this form since ArcaTax checked it (line {line}). Use the filing guide."
        values[f["field"]] = v if isinstance(v, str) else str(int(v))
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, values, auto_regenerate=False)
    writer.set_need_appearances_writer(True)
    acro = writer._root_object.get("/AcroForm")   # drop XFA so viewers use the AcroForm values
    acro = acro.get_object() if acro is not None else None
    if acro is not None and "/XFA" in acro:
        del acro["/XFA"]
    with open(out_path, "wb") as fh:
        writer.write(fh)
    try:
        out_path.chmod(0o600)
    except OSError:
        pass
    return ""


def fill_schedules(s: TaxReturnState, r: dict[str, Any], download: bool = False) -> dict[str, Any]:
    """Write returns/2026_<Schedule>_Draft.pdf for each schedule this return needs. A draft from an earlier run that no
    longer applies is removed, so an old figure cannot be filed by mistake."""
    year = s.tax_year
    wanted, notes = schedules(s, r)
    folder = ensure_private_dir(returns_dir())
    stems = [f"{year}_{FORMS[f][0].replace(' ', '')}" for f in FORMS]
    for stem in stems:
        for old in [*folder.glob(f"{stem}_Draft.pdf"), *folder.glob(f"{stem}_*_Draft.pdf")]:
            old.unlink()
    written: list[str] = []
    skipped: list[dict[str, str]] = []
    untested: list[str] = []
    fmap = field_map(year)
    for sch in wanted:
        name = FORMS[sch.form][0]
        label = name + (f" ({sch.suffix[1:]})" if sch.suffix else "")
        reason = sch.skip
        if not reason:
            blank = _blank(sch.form, year, download)
            if isinstance(blank, str):
                reason = blank
            else:
                irs_draft = blank.name.endswith("_draft.pdf")
                kind = "IRS_DRAFT_NOT_FOR_FILING" if irs_draft else "Draft"
                dest = folder / f"{year}_{name.replace(' ', '')}{sch.suffix}_{kind}.pdf"
                reason = _write(blank, fmap[sch.form], sch.lines, dest)
                if not reason:
                    written.append(str(dest))
                    if not is_tested(blank, FORMS[sch.form][1], year):
                        untested.append(name)
                    if irs_draft:
                        notes.append(f"{label} is filled on the IRS draft and must not be filed. Make it again once "
                                     "the IRS posts the final form.")
        if reason:
            skipped.append({"form": label, "reason": reason})
    return {"files": written, "untested": untested, "not_filled": skipped, "finish_by_hand": notes}
