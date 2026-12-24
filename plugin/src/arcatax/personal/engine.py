"""Deterministic Form 1040 calculator. No LLM math: pure functions over state + rules.

Lines are rounded to whole dollars the way the paper form does, and rounded values are
carried forward. Anything not modelled is reported in ``result["warnings"]`` rather than
silently ignored.
"""

from __future__ import annotations

import math
from fractions import Fraction
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any

import yaml

from ..core.paths import rules_path
from ..core import depreciation
from . import asset_books, foreign, home_sale, situations
from . import credits, dependent_care, new_deductions, premium_credit, year_end
from .eitc import compute_eitc
from .schema import (
    FilingStatus,
    Form1099B,
    Form1099G,
    Form1099K,
    Form1099MISC,
    Form1099DIV,
    Form1099INT,
    Form1099NEC,
    Form1099R,
    FormSSA1099,
    ItemizedDeductions,
    Owner,
    ScheduleCBusiness,
    ScheduleK1_1065,
    TaxReturnState,
)

D = Decimal
ZERO = D(0)
Form1040Result = dict[str, Any]


class IncompleteReturnError(ValueError):
    """Raised when the state lacks something the engine cannot guess (e.g. filing status)."""


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _dec(v: Any) -> Decimal:
    if isinstance(v, Decimal):
        return v
    return D(str(v))


def _deep_dec(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _deep_dec(v) for k, v in o.items()}
    if isinstance(o, list):
        return [_deep_dec(v) for v in o]
    if isinstance(o, bool) or o is None or isinstance(o, str):
        return o
    if isinstance(o, (int, float)):
        return D(str(o))
    return o


def rnd(x: Decimal | int | float) -> Decimal:
    """Round to whole dollars, half up (IRS convention)."""
    return _dec(x).quantize(D(1), rounding=ROUND_HALF_UP)


def pos(x: Decimal) -> Decimal:
    return x if x > 0 else ZERO


@lru_cache(maxsize=8)
def _load_rules_cached(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        return _deep_dec(yaml.safe_load(fh))


def load_rules(year: int = 2026) -> dict:
    return _load_rules_cached(str(rules_path(year)))


# ---------------------------------------------------------------------------
# tax computation primitives
# ---------------------------------------------------------------------------
def bracket_tax(taxable: Decimal, brackets: list[dict]) -> Decimal:
    """Exact (unrounded) tax from a bracket list."""
    tax, prev = ZERO, ZERO
    for b in brackets:
        top = b["up_to"]
        if top is None or taxable <= top:
            tax += pos(taxable - prev) * b["rate"]
            break
        tax += (top - prev) * b["rate"]
        prev = top
    return tax


def tax_table_midpoint(ti: Decimal) -> Decimal:
    """The IRS Tax Table taxes the midpoint of the row the income falls in."""
    if ti < 5:
        return ZERO
    if ti < 15:
        return D(10)
    if ti < 25:
        return D(20)
    if ti < 3000:
        return D(math.floor(ti / 25) * 25) + D("12.5")
    return D(math.floor(ti / 50) * 50) + D(25)


def regular_tax(ti: Decimal, brackets: list[dict], rules: dict) -> Decimal:
    """Tax per the Tax Table below the cutoff and the rate schedule above it, whole dollars."""
    ti = pos(ti)
    tt = rules["tax_table"]
    if tt["enabled"] and ti < tt["applies_below"]:
        return rnd(bracket_tax(tax_table_midpoint(ti), brackets))
    return rnd(bracket_tax(ti, brackets))


def qdcg_tax(ti: Decimal, preferential: Decimal, status: str, rules: dict) -> dict[str, Decimal]:
    """Qualified Dividends and Capital Gain Tax Worksheet."""
    brackets = rules["brackets"][status]
    ti = pos(ti)
    pref = min(pos(preferential), ti)
    ordinary = ti - pref
    z = rules["capital_gains"]["zero_rate_max"][status]
    f = rules["capital_gains"]["fifteen_rate_max"][status]
    top = ordinary + pref
    amt0 = pos(min(top, z) - ordinary)
    amt15 = pos(min(top, f) - max(ordinary, z))
    amt20 = pref - amt0 - amt15
    with_pref = regular_tax(ordinary, brackets, rules) + rnd(amt15 * D("0.15")) + rnd(amt20 * D("0.20"))
    all_ordinary = regular_tax(ti, brackets, rules)
    return {
        "taxable_income": ti,
        "preferential_income": pref,
        "ordinary_taxable_income": ordinary,
        "amount_at_0pct": amt0,
        "amount_at_15pct": amt15,
        "amount_at_20pct": amt20,
        "tax_with_preferential_rates": with_pref,
        "tax_all_ordinary": all_ordinary,
        "tax": min(with_pref, all_ordinary),
    }


def schedule_d_tax(ti: Decimal, qualified_dividends: Decimal, capital_gain: Decimal, unrecaptured_1250: Decimal,
                   rate_28: Decimal, status: str, rules: dict) -> dict[str, Decimal]:
    """Schedule D Tax Worksheet (2026 Instructions for Schedule D), keyed by its line numbers. Used when Schedule D
    line 18 or 19 has an amount. ``capital_gain`` is the smaller of Schedule D lines 15 and 16."""
    brackets = rules["brackets"][status]
    top_of_24 = next(b["up_to"] for b in brackets if b["rate"] == D("0.24"))
    L: dict[str, Decimal] = {"line_1": pos(ti), "line_9": pos(capital_gain)}
    t = L["line_1"]
    L["line_10"] = qualified_dividends + L["line_9"]
    L["line_11"] = unrecaptured_1250 + rate_28
    L["line_12"] = min(L["line_9"], L["line_11"])
    L["line_13"] = L["line_10"] - L["line_12"]
    L["line_14"] = pos(t - L["line_13"])
    L["line_16"] = min(t, rules["capital_gains"]["zero_rate_max"][status])
    L["line_17"] = min(L["line_14"], L["line_16"])
    L["line_18"] = pos(t - L["line_10"])
    L["line_19"] = min(t, top_of_24)
    L["line_20"] = min(L["line_14"], L["line_19"])
    L["line_21"] = max(L["line_18"], L["line_20"])
    L["line_22"] = L["line_16"] - L["line_17"]                                   # taxed at 0%
    L["line_23"] = min(t, L["line_13"])
    L["line_25"] = pos(L["line_23"] - L["line_22"])
    L["line_27"] = min(t, rules["capital_gains"]["fifteen_rate_max"][status])
    L["line_29"] = pos(L["line_27"] - (L["line_21"] + L["line_22"]))
    L["line_30"] = min(L["line_25"], L["line_29"])
    L["line_31"] = rnd(L["line_30"] * D("0.15"))
    L["line_33"] = L["line_23"] - (L["line_22"] + L["line_30"])
    L["line_34"] = rnd(L["line_33"] * D("0.20"))
    L["line_39"] = L["line_40"] = L["line_43"] = ZERO
    if unrecaptured_1250 > 0:
        excess = pos(L["line_10"] + L["line_21"] - t)
        L["line_39"] = pos(min(L["line_9"], unrecaptured_1250) - excess)
        L["line_40"] = rnd(L["line_39"] * D("0.25"))
    if rate_28 > 0:
        L["line_42"] = pos(t - (L["line_21"] + L["line_22"] + L["line_30"] + L["line_33"] + L["line_39"]))
        L["line_43"] = rnd(L["line_42"] * D("0.28"))
    L["line_44"] = regular_tax(L["line_21"], brackets, rules)
    L["line_45"] = L["line_31"] + L["line_34"] + L["line_40"] + L["line_43"] + L["line_44"]
    L["line_46"] = regular_tax(t, brackets, rules)
    L["tax"] = min(L["line_45"], L["line_46"])
    return L


def standard_mileage(b: ScheduleCBusiness, rules: dict) -> Decimal:
    """Business standard mileage deduction. 2026 has a rate for each half of the year, so a full-year total is refused."""
    if b.vehicle.needs_split:
        raise IncompleteReturnError(mileage_split_message(b))
    ex = rules["business"]
    return (b.vehicle.business_miles_h1 * ex["standard_mileage_rate_h1"]
            + b.vehicle.business_miles_h2 * ex["standard_mileage_rate_h2"]
            + b.vehicle.parking_and_tolls)


def mileage_split_message(b: ScheduleCBusiness) -> str:
    return (f"[Schedule C '{b.name}'] The IRS changed the business mileage rate on July 1, 2026. How many business miles "
            "were driven January 1 to June 30, and how many July 1 to December 31? Enter them as business_miles_h1 and "
            "business_miles_h2, and leave out business_miles.")


def marginal_rate(ti: Decimal, brackets: list[dict]) -> Decimal:
    prev = ZERO
    for b in brackets:
        if b["up_to"] is None or ti <= b["up_to"]:
            return b["rate"]
        prev = b["up_to"]
    return brackets[-1]["rate"]


# ---------------------------------------------------------------------------
# main entry point
# ---------------------------------------------------------------------------
NOT_MODELLED = "not modelled by ArcaTax; confirm with a preparer"


def _retirement_distributions(state: TaxReturnState, rules: dict, warnings: list[str]) -> dict[str, Any]:
    """Form 1099-R records -> Form 1040 lines 4a/4b/5a/5b, box 4 withholding, and the early-distribution
    additional tax (2026 Schedule 2 line 5). Raises IncompleteReturnError when an answer is needed first."""
    rd = rules["retirement_distributions"]
    modelled = set(rd["modelled_codes"])
    forms = [f for f in state.forms_1099 if isinstance(f, Form1099R)]
    legacy = state.other_income.ira_pension_taxable
    if forms and legacy > 0:
        raise IncompleteReturnError(
            "Both a pre-computed IRA/pension amount (other_income.ira_pension_taxable) and Form 1099-R records are "
            "entered, so the same income could be counted twice. Set other_income.ira_pension_taxable to 0 and "
            "keep one 1099-R record per form, or remove the 1099-R records.")
    out = {"ira_gross": ZERO, "ira_taxable": legacy, "pension_gross": ZERO, "pension_taxable": ZERO,
           "withheld": ZERO, "additional_tax": ZERO, "form_5329_required": False, "form_5329": [], "rows": []}
    penalized_simple = True        # every penalty is plain code 1, on the full taxable amount, no rollover
    by_owner: dict[Owner, dict[str, Any]] = {}
    claimed: set[Owner] = set()
    for f in forms:
        codes = set(f.box7_codes)
        tag = f"1099-R '{f.payer}' (code {f.box7_codes})"
        row: dict[str, Any] = {"id": f.id, "payer": f.payer, "codes": f.box7_codes, "ira": f.box7_ira_sep_simple,
                               "gross": f.box1_gross_distribution, "flags": []}
        if "G" in codes and codes <= modelled:
            base = ZERO
            row["flags"].append("direct rollover (code G): not taxable")
        elif not codes <= modelled:
            if f.taxable_amount_user is None:
                raise IncompleteReturnError(
                    f"{tag}: code(s) {''.join(sorted(codes - modelled))} are {NOT_MODELLED}. Ask the user for the "
                    "taxable amount (from a preparer or the IRS instructions) and save it as taxable_amount_user.")
            base = f.taxable_amount_user
            row["flags"].append(f"code(s) {''.join(sorted(codes - modelled))}: {NOT_MODELLED}; "
                                "user's taxable amount used, no additional tax computed")
            warnings.append(f"{tag}: {NOT_MODELLED}. The user's taxable amount is used and no additional tax is "
                            "computed.")
        elif f.box2b_taxable_not_determined:
            if f.taxable_amount_user is None:
                raise IncompleteReturnError(
                    f"{tag}: box 2b says the taxable amount was not determined. Ask the user for the taxable amount "
                    "and save it as taxable_amount_user; ArcaTax does not compute it.")
            base = f.taxable_amount_user
        else:
            base = f.box2a_taxable_amount
            if f.taxable_amount_user is not None:
                warnings.append(f"{tag}: taxable_amount_user is ignored because box 2b 'not determined' is not "
                                "checked; box 2a is used.")
        taxable = pos(base - f.rolled_over_amount)
        if f.rolled_over_amount:
            row["flags"].append("rollover")
        row["taxable"] = taxable

        tax = ZERO
        if codes <= modelled and ("1" in codes or "S" in codes) and taxable > 0:
            ans = f.early_exception_claimed.value
            if ans == "unknown":
                raise IncompleteReturnError(
                    f"{tag}: does any exception to the additional tax on early distributions apply (Form 5329)? "
                    "Ask the user and save early_exception_claimed as yes or no before calculating.")
            rate = rd["simple_ira_first_two_years_rate"] if "S" in codes else rd["early_distribution_additional_tax_rate"]
            excepted = ZERO
            if ans == "yes":
                if f.early_exception_amount is None:
                    excepted = taxable
                    warnings.append(f"{tag}: an exception to the additional tax was claimed for the whole amount. If it "
                                    "covers only part, give early_exception_amount. Which exceptions qualify is not modelled; "
                                    "check with a preparer.")
                else:
                    excepted = min(f.early_exception_amount, taxable)
                row["flags"].append(f"exception claimed for {rnd(excepted)} (Form 5329)")
                penalized_simple = False
                claimed.add(f.owner)
            tax = (taxable - excepted) * rate
            if ans != "yes" and (codes != {"1"} or f.rolled_over_amount or taxable != base):
                penalized_simple = False
            early = by_owner.setdefault(f.owner, {"1": ZERO, "2": ZERO, "4": ZERO, "numbers": set()})
            early["1"] += taxable
            early["2"] += excepted
            early["4"] += tax
            if excepted:
                early["numbers"].add(f.early_exception_number)
        row["additional_tax"] = tax
        if f.box7_ira_sep_simple and (f.qcd_any.value == "yes" or "Y" in codes):
            row["flags"].append(f"qualified charitable distribution: {NOT_MODELLED}")
            warnings.append(f"{tag}: part went directly to charity (QCD). That is {NOT_MODELLED}; the taxable "
                            "amount shown may be too high.")
        if f.box7_ira_sep_simple:
            out["ira_gross"] += f.box1_gross_distribution
            out["ira_taxable"] += taxable
        else:
            out["pension_gross"] += f.box1_gross_distribution
            out["pension_taxable"] += taxable
        out["withheld"] += f.box4_federal_withheld
        out["additional_tax"] += tax
        out["rows"].append(row)
    out["additional_tax"] = rnd(out["additional_tax"])
    out["form_5329_required"] = bool(claimed) or (bool(out["additional_tax"]) and not penalized_simple)
    out["form_5329"] = []
    for owner, early in by_owner.items():
        if owner not in claimed:
            continue
        numbers = {n for n in early["numbers"] if n}
        out["form_5329"].append({"owner": owner.value, "1": rnd(early["1"]), "2": rnd(early["2"]),
                                 "2_number": "99" if len(numbers) > 1 else "".join(numbers),
                                 "3": rnd(early["1"]) - rnd(early["2"]), "4": rnd(early["4"])})
    return out


def _k1_section_179(k1s: list, k1_adj: dict, partners: list, business_income: Decimal, year: int,
                    own_179: Decimal, warnings: list[str]) -> list[dict[str, Any]]:
    """Section 179 passed through on K-1 box 11 (S corporation) or 12 (partnership), after material participation,
    basis, the business-income limit and the yearly dollar limit."""
    found = [(k, "1120s", n, k.box11_section_179, k1_adj[k.id]["basis_left"]) for n, k in enumerate(k1s)]
    found += [(p["k"], "1065", n, p["k"].box12_section_179, p["basis_left"]) for n, p in enumerate(partners)]
    room = min(pos(business_income), pos(D(depreciation.rules(year)["section_179"]["limit"]) - own_179))
    out = []
    for k, source, n, box, basis_left in found:
        elected = box + k.section_179_carryover
        if not elected:
            continue
        allowed = ZERO
        if not k.material_participation:
            warnings.append(f"K-1 '{k.label}': Section 179 from a business you do not materially participate in is "
                            "passive; ArcaTax does not deduct it. See a professional.")
        else:
            allowed = min(elected, room, elected if basis_left is None else basis_left)
            room -= allowed
            if allowed < elected:
                warnings.append(f"K-1 '{k.label}': {rnd(elected - allowed)} of Section 179 is over your basis or the "
                                f"limits and waits for {year + 1}. Enter it then as section_179_carryover.")
        out.append({"id": k.id, "source": source, "index": n, "allowed": allowed, "carried": elected - allowed})
    return out


def _partner_k1(k: ScheduleK1_1065, warnings: list[str]) -> dict[str, Any]:
    """One partnership K-1 after the basis limit (IRC 704(d), 731(a); the Worksheet for Adjusting the Basis of a Partner's
    Interest in the Partner's Instructions for Schedule K-1). Without a starting basis nothing is limited."""
    box1 = k.box1_ordinary_business_income
    amounts = {"ordinary": box1, "rental": k.box2_net_rental_real_estate, "other_rental": k.box3_other_net_rental,
               "short": k.box8_net_short_term_gain, "long": k.box9a_net_long_term_gain, "charity": -k.box13a_cash_contributions}
    losses = -sum((min(v, ZERO) for v in amounts.values()), ZERO)
    gain, fraction, basis_left = ZERO, D(1), None
    if k.basis_start_of_year is not None:
        basis = (k.basis_start_of_year + k.cash_contributed + k.liabilities_end - k.liabilities_beginning
                 + sum((pos(v) for v in amounts.values()), ZERO) + k.box5_interest + k.box6a_ordinary_dividends
                 + k.box7_royalties
                 - k.box19a_distributions)
        gain = pos(-basis)
        room = pos(pos(basis) - k.box18c_nondeductible)
        basis_left = pos(room - losses)
        if losses > room:
            fraction = room / losses
            warnings.append(f"K-1 '{k.label}': losses and gifts of {rnd(losses)} are limited to your basis in the partnership; "
                            f"{rnd(losses - room)} waits for a later year. Keep a record of it.")
        if gain:
            warnings.append(f"K-1 '{k.label}': distributions exceed your basis by {rnd(gain)}; treated as long-term capital "
                            "gain.")
    if losses and k.nonrecourse_end:
        warnings.append(f"K-1 '{k.label}': you have losses and a share of nonrecourse debt. The at-risk rules (Form 6198) may "
                        "limit the loss further; ArcaTax does not compute them. See a professional.")
    p = {n: v if v >= 0 else v * fraction for n, v in amounts.items()}
    p["charity"] = -p["charity"]
    se = k.box14a_self_employment
    if box1 < 0 and not k.limited_partner:              # only the deductible part of a loss goes on Schedule SE
        if k.material_participation:
            se += p["ordinary"] - box1
        else:
            se -= box1
            warnings.append(f"K-1 '{k.label}': your loss is passive, so it is left out of self-employment earnings. If part of it "
                            "is deductible this year, your self-employment tax could be lower.")
    return {**p, "k": k, "gain": gain, "fraction": fraction, "se": se, "half_se": ZERO, "basis_left": basis_left}


def _statement_income(state: TaxReturnState, warnings: list[str]) -> dict[str, Any]:
    """Form 1099-G, 1099-MISC and 1099-K amounts: unemployment (Schedule 1 line 7), other income (line 8z) and
    their withholding."""
    unemployment = other = withheld = ZERO
    for f in state.forms_1099:
        if isinstance(f, Form1099G):
            unemployment += f.box1_unemployment
            withheld += f.box4_federal_withheld
            if f.box2_state_refund and state.other_income.state_refund is None:
                raise IncompleteReturnError(
                    "1099-G box 2 shows a state tax refund. Whether it is taxable depends on last year's deductions: "
                    "set other_income.state_refund with the amount and itemized_last_year (and the 2025 figures it "
                    "asks for).")
        elif isinstance(f, Form1099MISC):
            other += f.box3_other_income + f.box8_substitute_payments
            withheld += f.box4_federal_withheld
        elif isinstance(f, Form1099K):
            withheld += f.box4_federal_withheld
    if unemployment and state.other_income.unemployment:
        raise IncompleteReturnError(
            "Unemployment is entered both on a 1099-G record and as other_income.unemployment, so it could be counted "
            "twice. Set other_income.unemployment to 0 and keep the 1099-G record, or remove the record.")
    misc = [f for f in state.forms_1099 if isinstance(f, Form1099MISC)]
    rentals = state.schedule_e
    if sum((f.box1_rents for f in misc), ZERO) > sum((r.rents_received for r in rentals), ZERO):
        warnings.append("1099-MISC box 1 rents are more than the rents on your rental schedules. ArcaTax does not add "
                        "them by itself: enter them on the rental (or business) they came from.")
    if sum((f.box2_royalties for f in misc), ZERO) > sum((r.royalties_received for r in rentals), ZERO):
        warnings.append("1099-MISC box 2 royalties are more than the royalties on your Schedule E entries. ArcaTax does "
                        "not add them by itself: enter them as a royalty entry (or on Schedule C).")
    ks = [f for f in state.forms_1099 if isinstance(f, Form1099K)]
    business = sum((f.box1a_gross_payments for f in ks if f.received_for == "business"), ZERO)
    if business > sum((b.gross_receipts for b in state.schedule_c), ZERO):
        warnings.append("Your 1099-K business payments are more than your Schedule C gross receipts. Check that the "
                        "receipts include them.")
    if sum((f.box1a_gross_payments for f in ks if f.received_for == "rental"), ZERO) > sum(
            (r.rents_received for r in rentals), ZERO):
        warnings.append("Your 1099-K rental payments are more than your rents received.")
    if any(f.received_for == "personal_items" for f in ks):
        warnings.append("1099-K for personal items sold: a gain is taxable (enter each sale as a 1099-B record with "
                        "reported_to_you false); a loss on a personal item is not deductible.")
    if any(f.received_for == "unknown" for f in ks):
        warnings.append("Say what each 1099-K's payments were for (received_for). Box 1a is not added to income.")
    return {"unemployment": unemployment, "other": rnd(other), "withheld": withheld}


def social_security_worksheet(benefits: Decimal, other_income: Decimal, tax_exempt_interest: Decimal,
                              adjustments: Decimal, status: str, lived_apart: bool, rules: dict) -> dict[str, Decimal]:
    """Pub. 915 (2026) Worksheet 1, keyed by its line numbers. ``line_19`` is Form 1040 line 6b.

    Line 5 (adoption benefits, foreign earned income and similar exclusions) is always zero: not modelled.
    ``adjustments`` is Schedule 1 lines 11-20, 23 and 25, so student loan interest is not part of it.
    """
    ss = rules["social_security_benefits"]
    L: dict[str, Decimal] = {"line_1": benefits, "line_2": rnd(benefits * ss["first_rate"]), "line_3": other_income,
                             "line_4": tax_exempt_interest, "line_5": ZERO}
    L["line_6"] = L["line_2"] + other_income + tax_exempt_interest
    L["line_7"] = adjustments
    L["line_8"] = pos(L["line_6"] - L["line_7"])
    L["line_18"] = rnd(benefits * ss["second_rate"])
    if status == "mfs" and not lived_apart:         # no base amount: skip lines 9-16
        L["line_17"] = rnd(L["line_8"] * ss["second_rate"])
    else:
        key = "mfj" if status == "mfj" else "default"
        L["line_9"] = ss["base_amount"][key]
        L["line_10"] = pos(L["line_8"] - L["line_9"])
        L["line_11"] = ss["second_band"][key]
        L["line_12"] = pos(L["line_10"] - L["line_11"])
        L["line_13"] = min(L["line_10"], L["line_11"])
        L["line_14"] = rnd(L["line_13"] * ss["first_rate"])
        L["line_15"] = min(L["line_2"], L["line_14"])
        L["line_16"] = rnd(L["line_12"] * ss["second_rate"])
        L["line_17"] = L["line_15"] + L["line_16"]
    L["line_19"] = min(L["line_17"], L["line_18"])
    return L


def excess_social_security(w2s: list, rules: dict, warnings: list[str]) -> Decimal:
    """Schedule 3 line 11: Social Security tax withheld above the yearly maximum, worked out person by person
    (IRS Tax Topic 608). Only two or more employers give a credit; one employer's own over-withholding does not.

    W-2s with the same nickname are one employer. The default nickname "W-2" is never grouped.
    """
    ss = rules["social_security"]
    maximum = ss["wage_base"] * ss["employee_rate"]
    total_credit = ZERO
    for owner in (Owner.TAXPAYER, Owner.SPOUSE):
        by_employer: dict[str, Decimal] = {}
        for w in w2s:
            if w.owner == owner:
                name = w.employer_name.strip().lower()
                key = w.id if name == "w-2" else name
                by_employer[key] = by_employer.get(key, ZERO) + w.box4_ss_withheld
        if any(v > maximum + 1 for v in by_employer.values()):        # $1 allows for cents rounded on the W-2
            warnings.append(
                f"One employer withheld more than the {_money(maximum)} Social Security maximum ({owner.value}). That "
                "part is not a credit on your return: ask the employer to correct it, or file Form 843.")
        credit = pos(sum((min(v, maximum) for v in by_employer.values()), ZERO) - maximum)
        if credit > 0:
            warnings.append(
                f"Excess Social Security credit for the {owner.value} assumes the W-2s are from different employers. "
                "Give two W-2s from the same employer the same nickname.")
        total_credit += credit
    return rnd(total_credit)


def _form_8889(state: TaxReturnState, rules: dict, warnings: list[str]) -> list[dict[str, Any]]:
    """One Form 8889 per person with an HSA, keyed by its line numbers. Raises IncompleteReturnError when an answer
    is needed or the case is not modelled. The last-month rule is not applied."""
    h = rules["hsa"]
    accounts = state.hsa
    code_w = {o: sum((b.amount for w in state.w2s if w.owner == o for b in w.box12 if b.code.upper() == "W"), ZERO)
              for o in (Owner.TAXPAYER, Owner.SPOUSE)}
    if not accounts:
        if any(code_w.values()):
            warnings.append("A W-2 shows HSA contributions (box 12 code W), so Form 8889 is required. Add the HSA "
                            "coverage and any withdrawals (update_other_inputs 'hsa').")
        return []
    if state.adjustments.hsa_deduction > 0:
        raise IncompleteReturnError(
            "Both a pre-computed HSA deduction (adjustments.hsa_deduction) and HSA records are entered. Set "
            "adjustments.hsa_deduction to 0 and keep the HSA records, or remove the records.")
    if len({a.owner for a in accounts}) != len(accounts):
        raise IncompleteReturnError("Enter one HSA record per person, with all of that person's HSAs added together.")
    shared = len(accounts) == 2 and any(a.months_family for a in accounts)
    if shared:
        if any(a.months_self_only for a in accounts) or accounts[0].months_family != accounts[1].months_family:
            raise IncompleteReturnError(
                "Both spouses have an HSA and their coverage differs or changed during the year. Splitting that "
                f"limit is {NOT_MODELLED}.")
        if accounts[0].family_share_pct + accounts[1].family_share_pct != 100:
            raise IncompleteReturnError("The two spouses' family_share_pct must add up to 100.")

    year, prof = state.tax_year, state.profile
    forms = []
    for a in accounts:
        who = a.owner.value
        born = prof.taxpayer_birth_year if a.owner == Owner.TAXPAYER else prof.spouse_birth_year
        if born is None:
            raise IncompleteReturnError(f"The {who}'s birth year is needed for the HSA limit (catch-up at 55).")
        months = a.months_self_only + a.months_family
        base = (h["self_only_limit"] * a.months_self_only + h["family_limit"] * a.months_family) / 12
        if shared:
            base = base * a.family_share_pct / 100
        catch_up = h["catch_up"] * months / 12 if year - born >= h["catch_up_age"] else ZERO
        line_2 = rnd(a.your_contributions)
        line_8 = rnd(base + catch_up)
        line_9 = rnd(code_w[a.owner])
        if line_9 > line_8:
            raise IncompleteReturnError(
                f"The employer put {_money(line_9)} into the {who}'s HSA, above the {_money(line_8)} limit for the "
                f"months entered. Excess employer contributions are {NOT_MODELLED}. Check the eligible months.")
        line_12 = line_8 - line_9
        line_13 = min(line_2, line_12)
        excess = line_2 - line_13
        if excess > 0:
            if a.excess_withdrawn_by_due_date.value != "yes":
                raise IncompleteReturnError(
                    f"The {who} put {_money(excess)} more into the HSA than the limit allows. Will the extra and its "
                    "earnings be withdrawn by the filing due date (excess_withdrawn_by_due_date)? If not, the 6% tax "
                    f"on Form 5329 is {NOT_MODELLED}.")
            warnings.append(f"HSA ({who}): withdraw the {_money(excess)} excess and its earnings by the due date. "
                            "The earnings are income; add them to other_income.")
        if months < 12:
            warnings.append(f"HSA ({who}): the limit is prorated by eligible months. If you were eligible on "
                            "December 1, the last-month rule may allow more; it is not applied.")
        line_14c = rnd(a.distributions - a.rolled_over_or_excess_returned)
        line_15 = rnd(a.qualified_medical_expenses)
        line_16 = pos(line_14c - line_15)
        line_17b = ZERO
        if line_16 > 0:
            if a.penalty_exception_amount is None:
                raise IncompleteReturnError(
                    f"The {who} took {_money(line_16)} from the HSA that did not pay medical costs. How much of it was "
                    "taken after age 65, disability or death (penalty_exception_amount, 0 if none)?")
            line_17b = rnd(pos(line_16 - a.penalty_exception_amount) * h["additional_tax_rate"])
        forms.append({"owner": who, "line_2": line_2, "line_3": line_8, "line_8": line_8, "line_9": line_9,
                      "line_12": line_12, "line_13": line_13, "line_14a": rnd(a.distributions),
                      "line_14c": line_14c, "line_15": line_15, "line_16": line_16, "line_17b": line_17b})
    if state.itemized is not None and state.itemized.medical_and_dental > 0 and any(f["line_15"] for f in forms):
        warnings.append("Medical costs paid from the HSA cannot also be in the Schedule A medical total. Check that "
                        "they are left out.")
    return forms


def _ira_deduction(state: TaxReturnState, rules: dict, status: str, magi: Decimal, compensation: dict,
                   warnings: list[str]) -> list[dict[str, Any]]:
    """Traditional IRA deduction per person (Pub. 590-A Worksheet 1-2). ``compensation`` is by Owner."""
    adj, prof, r = state.adjustments, state.profile, rules["ira"]
    contributions = {Owner.TAXPAYER: adj.ira_contribution_taxpayer, Owner.SPOUSE: adj.ira_contribution_spouse}
    if not any(contributions.values()):
        return []
    if adj.ira_deduction > 0:
        raise IncompleteReturnError(
            "Both a pre-computed IRA deduction (adjustments.ira_deduction) and IRA contributions are entered. Set "
            "adjustments.ira_deduction to 0 and keep the contributions.")
    if status != "mfj" and contributions[Owner.SPOUSE] > 0:
        raise IncompleteReturnError("A spouse's IRA contribution belongs only on a joint return.")
    self_plan = adj.sep_ira_contribution + adj.solo_401k_employee_deferral + adj.solo_401k_employer_contribution > 0
    business_owners = {b.owner for b in (*state.schedule_c, *state.schedule_f)}
    covered = {o: any(w.box13_retirement_plan for w in state.w2s if w.owner == o) or (self_plan and o in business_owners)
               for o in (Owner.TAXPAYER, Owner.SPOUSE)}
    apart = status == "mfs" and prof.lived_apart_from_spouse_all_year
    table = "single" if apart else status

    rows = []
    # the higher earner first: the other spouse may use what is left of their compensation
    for owner in sorted((o for o in contributions if contributions[o] > 0), key=lambda o: -compensation[o]):
        born = prof.taxpayer_birth_year if owner == Owner.TAXPAYER else prof.spouse_birth_year
        if born is None:
            raise IncompleteReturnError(f"The {owner.value}'s birth year is needed for the IRA limit.")
        limit = r["contribution_limit"] + (r["catch_up"] if state.tax_year - born >= r["catch_up_age"] else ZERO)
        other = Owner.SPOUSE if owner == Owner.TAXPAYER else Owner.TAXPAYER
        phase = None
        if covered[owner]:
            phase = r["phaseout"]["covered"][table]
        elif status == "mfj" and covered[other]:
            phase = r["phaseout"]["spouse_covered_only"]["mfj"]
        elif status == "mfs" and not apart:
            if adj.spouse_covered_by_workplace_plan == "unknown":
                raise IncompleteReturnError(
                    "Is your spouse in a retirement plan at work? It decides your IRA deduction when filing separately "
                    "(adjustments.spouse_covered_by_workplace_plan: yes or no).")
            if adj.spouse_covered_by_workplace_plan == "yes":
                phase = r["phaseout"]["spouse_covered_only"]["mfs"]
        allowed = limit
        if phase:
            if state.forms_1099 and any(isinstance(f, FormSSA1099) for f in state.forms_1099):
                raise IncompleteReturnError(
                    "Social Security benefits together with an IRA contribution and a workplace plan need the Pub. 590-A "
                    f"Appendix B worksheets, which are {NOT_MODELLED}.")
            low, high = phase
            if magi >= high:
                allowed = ZERO
            elif magi > low:
                step = r["round_up_to"]
                raw = (high - magi) * limit / (high - low)
                allowed = max(D(math.ceil(raw / step)) * step, r["minimum_reduced_deduction"])
        available = compensation[owner]
        if status == "mfj" and compensation[owner] <= compensation[other]:
            available = max(available, compensation[owner] + compensation[other] - contributions[other])
        deduction = rnd(min(allowed, contributions[owner], pos(available)))
        within = min(contributions[owner], limit, pos(available))
        excess = rnd(contributions[owner] - within)
        nondeductible = rnd(within) - deduction
        if excess > 0:
            warnings.append(
                f"IRA ({owner.value}): {_money(excess)} is more than the contribution limit or your earned income. "
                "Withdraw it and its earnings by the filing due date, or a 6% tax applies (not computed).")
        if nondeductible > 0:
            warnings.append(f"IRA ({owner.value}): {_money(nondeductible)} is not deductible. File Form 8606 to record "
                            "it (ArcaTax does not complete that form).")
        rows.append({"owner": owner.value, "contribution": rnd(contributions[owner]), "limit": rnd(limit),
                     "deduction": deduction, "nondeductible": nondeductible})
    warnings.append("IRA limit: Roth IRA contributions count toward the same yearly limit; tell a preparer if you made any.")
    return rows


def compute_return(state: TaxReturnState, rules: dict | None = None) -> Form1040Result:
    rules = rules or load_rules(state.tax_year)
    prof = state.profile
    if prof.filing_status is None:
        raise IncompleteReturnError("filing_status is required before the return can be calculated.")
    status = prof.filing_status.value
    year = state.tax_year
    warnings: list[str] = []
    R: Form1040Result = {"tax_year": year, "filing_status": status}
    state, R["depreciation"], asset_warnings = asset_books.apply(state)
    warnings.extend(asset_warnings)
    sold = asset_books.business_sales(state, R["depreciation"])
    other_gains, gain_1231 = rnd(sold["ordinary"]), rnd(sold["capital"])     # Schedule 1 line 4, Schedule D line 11
    R["form_4797"] = {"ordinary": other_gains, "long_term_capital_gain": gain_1231, "lookback": rnd(sold["lookback"]),
                      "properties": sold["properties"]} if sold["sold"] else None
    business_1231 = gain_1231 - rnd(sold["rental_capital"])      # a business's own property: not investment income

    # ---- W-2 ---------------------------------------------------------------
    w2_wages = sum((w.box1_wages for w in state.w2s), ZERO)
    w2_withheld = sum((w.box2_federal_withheld for w in state.w2s), ZERO)
    medicare_wages = sum((w.box5_medicare_wages for w in state.w2s), ZERO)
    medicare_withheld = sum((w.box6_medicare_withheld for w in state.w2s), ZERO)
    ss_wages_by_owner = {Owner.TAXPAYER: ZERO, Owner.SPOUSE: ZERO}
    for w in state.w2s:
        ss_wages_by_owner[w.owner] += w.box3_ss_wages + w.box7_ss_tips

    # ---- 1099-INT / DIV / B / NEC ----------------------------------------
    ints = [f for f in state.forms_1099 if isinstance(f, Form1099INT)]
    divs = [f for f in state.forms_1099 if isinstance(f, Form1099DIV)]
    bs = [f for f in state.forms_1099 if isinstance(f, Form1099B)]
    necs = [f for f in state.forms_1099 if isinstance(f, Form1099NEC)]

    k1s = state.k1_1120s

    # ---- 1099-R ------------------------------------------------------------
    rdist = _retirement_distributions(state, rules, warnings)

    stmt = _statement_income(state, warnings)

    # ---- SSA-1099 (lines 6a/6b are worked out after the adjustments) ------
    ssas = [f for f in state.forms_1099 if isinstance(f, FormSSA1099)]
    if ssas and state.other_income.social_security_taxable > 0:
        raise IncompleteReturnError(
            "Both a pre-computed taxable Social Security amount (other_income.social_security_taxable) and SSA-1099 "
            "records are entered, so the same benefits could be counted twice. Set "
            "other_income.social_security_taxable to 0 and keep the SSA-1099 records, or remove the records.")
    ss_benefits = rnd(sum((f.box5_net_benefits for f in ssas), ZERO))
    if ss_benefits < 0:
        raise IncompleteReturnError(
            "Social Security repaid in 2026 is more than the benefits paid (total box 5 is negative). The deduction "
            f"or credit for that is {NOT_MODELLED}.")
    ss_withheld = sum((f.box6_voluntary_withheld for f in ssas), ZERO)

    # ---- HSA (Form 8889) ---------------------------------------------------
    hsa = _form_8889(state, rules, warnings)
    hsa_taxable = sum((f["line_16"] for f in hsa), ZERO)
    hsa_deduction = sum((f["line_13"] for f in hsa), ZERO)
    hsa_additional_tax = sum((f["line_17b"] for f in hsa), ZERO)

    # ---- S-corp basis limits (only when basis was supplied) ---------------
    k1_adj: dict[str, dict[str, Decimal]] = {}
    form_7203: list[dict[str, Any]] = []
    for n, k in enumerate(k1s):
        ordinary = k.box1_ordinary_business_income
        excess_dist_gain = ZERO
        allowed_fraction = D(1)          # of the box 1 loss
        basis_left = None
        rentals = (k.box2_net_rental_real_estate, k.box3_other_net_rental)
        other_losses = any(v < 0 for v in (*rentals, k.box7_net_short_term_gain, k.box8a_net_long_term_gain))
        prior_loss = k.prior_suspended_basis_loss
        basis_suspended = ZERO
        if prior_loss and k.stock_basis_start_of_year is None:
            warnings.append(f"K-1 '{k.label}': a suspended loss from earlier years needs your stock basis before it can "
                            "be used; it is left out.")
        if k.stock_basis_start_of_year is not None:
            increases = (
                pos(ordinary) + pos(k.box2_net_rental_real_estate) + pos(k.box3_other_net_rental)
                + k.box4_interest + k.box5a_ordinary_dividends + k.box6_royalties + pos(k.box7_net_short_term_gain)
                + pos(k.box8a_net_long_term_gain)
            )
            pool = k.stock_basis_start_of_year + k.stock_contributions + increases
            excess_dist_gain = pos(k.box16d_distributions - pool)
            after_distributions = pos(pool - k.box16d_distributions)
            remaining = pos(after_distributions - k.box16c_nondeductible)
            loss = pos(-ordinary) + prior_loss
            allowed = min(loss, remaining)
            basis_left = remaining - allowed
            basis_suspended = loss - allowed
            if loss:
                if allowed < loss:
                    warnings.append(
                        f"K-1 '{k.label}': ordinary loss of {rnd(loss)} limited to stock basis; "
                        f"{rnd(loss - allowed)} is suspended (Form 7203)."
                    )
                allowed_fraction = allowed / loss
                ordinary = pos(ordinary) - allowed
            if excess_dist_gain > 0:
                warnings.append(
                    f"K-1 '{k.label}': distributions exceed basis by {rnd(excess_dist_gain)}; "
                    "treated as long-term capital gain."
                )
            if loss or k.box16d_distributions or other_losses:
                form_7203.append({                                      # a 179 deduction is not on our 7203 rows
                    "index": n, "other_losses": other_losses or bool(k.box11_section_179 or k.section_179_carryover),
                    "1": rnd(k.stock_basis_start_of_year), "2": rnd(k.stock_contributions),
                    "3a": rnd(pos(k.box1_ordinary_business_income)), "3b": rnd(pos(rentals[0])),
                    "3c": rnd(pos(rentals[1])), "3d": rnd(k.box4_interest), "3e": rnd(k.box5a_ordinary_dividends),
                    "3g": rnd(pos(k.box7_net_short_term_gain) + pos(k.box8a_net_long_term_gain)), "4": rnd(increases),
                    "5": rnd(pool), "6": rnd(k.box16d_distributions), "7": rnd(after_distributions),
                    "8a": rnd(k.box16c_nondeductible), "9": rnd(k.box16c_nondeductible), "10": rnd(remaining),
                    "11": rnd(allowed), "14": rnd(allowed), "15": rnd(remaining - allowed),
                    "35a": rnd(loss), "35c": rnd(allowed), "35e": rnd(loss - allowed),
                })
        elif ordinary < 0 or k.box16d_distributions or other_losses:
            warnings.append(f"K-1 '{k.label}': a loss or distribution calls for Form 7203. Give your stock basis at "
                            "the start of the year so it can be limited and filled.")
        k1_adj[k.id] = {"ordinary": ordinary, "excess_dist_gain": excess_dist_gain, "allowed_fraction": allowed_fraction,
                       "basis_left": basis_left,
                        "suspended": basis_suspended if k.stock_basis_start_of_year is not None else prior_loss}

    partners = [_partner_k1(k, warnings) for k in state.k1_1065]

    # ---- Interest / dividends (lines 2a,2b,3a,3b) ---------------------------
    trusts = state.k1_1041
    line_2a = rnd(sum((i.box8_tax_exempt_interest for i in ints), ZERO)
                  + sum((t.box14a_tax_exempt_interest for t in trusts), ZERO)
                  + sum((d.box12_exempt_interest_dividends for d in divs), ZERO))
    k1_interest = sum((k.box4_interest for k in k1s), ZERO) + sum((p["k"].box5_interest for p in partners), ZERO)
    line_2b = rnd(sum((i.box1_interest + i.box3_us_obligations_interest for i in ints), ZERO) + k1_interest
                  + sum((t.box1_interest for t in trusts), ZERO))
    line_3b = rnd(sum((d.box1a_ordinary_dividends for d in divs), ZERO)
                  + sum((t.box2a_ordinary_dividends for t in trusts), ZERO)
                  + sum((k.box5a_ordinary_dividends for k in k1s), ZERO)
                  + sum((p["k"].box6a_ordinary_dividends for p in partners), ZERO))
    line_3a = rnd(sum((d.box1b_qualified_dividends for d in divs), ZERO)
                  + sum((t.box2b_qualified_dividends for t in trusts), ZERO)
                  + sum((k.box5b_qualified_dividends for k in k1s), ZERO)
                  + sum((p["k"].box6b_qualified_dividends for p in partners), ZERO))

    # ---- Schedule D ------------------------------------------------------------
    def gain(t: Form1099B) -> Decimal:
        return t.proceeds - t.cost_basis + t.wash_sale_loss_disallowed

    st_sales = sum((gain(t) for t in bs if t.term == "short"), ZERO)
    lt_sales = sum((gain(t) for t in bs if t.term == "long"), ZERO)
    st_k1 = sum((k.box7_net_short_term_gain for k in k1s), ZERO) + sum((p["short"] for p in partners), ZERO)
    st_k1 += sum((t.box3_short_term_gain - t.box11c_short_term_loss_carryover for t in trusts), ZERO)
    lt_k1 = sum((k.box8a_net_long_term_gain for k in k1s), ZERO) + sum((p["long"] for p in partners), ZERO)
    lt_k1 += sum((t.box4a_long_term_gain - t.box11d_long_term_loss_carryover for t in trusts), ZERO)
    cap_dist = sum((d.box2a_capital_gain_distributions for d in divs), ZERO)
    excess_dist = sum((v["excess_dist_gain"] for v in k1_adj.values()), ZERO) + sum((p["gain"] for p in partners), ZERO)
    home = home_sale.compute(state.home_sale, status) if state.home_sale else None
    R["home_sale"] = home and {k: v for k, v in home.items() if k != "row"}
    if home:
        if home["term"] == "long":
            lt_sales += home["taxable"]
        else:
            st_sales += home["taxable"]
    st_net = rnd(st_sales + st_k1 - state.carryovers.short_term)
    lt_net = rnd(lt_sales + lt_k1 + cap_dist + excess_dist + gain_1231
                 - state.carryovers.long_term)
    net_cap = st_net + lt_net
    loss_limit = rules["capital_gains"]["net_capital_loss_limit"]["mfs" if status == "mfs" else "default"]
    if net_cap >= 0:
        line_7 = net_cap
        allowed_loss = ZERO
    else:
        allowed_loss = min(-net_cap, loss_limit)
        line_7 = -allowed_loss
    carry_total = pos(-net_cap - allowed_loss) if net_cap < 0 else ZERO
    st_carry = pos(pos(-st_net) - pos(lt_net) - allowed_loss) if st_net < 0 else ZERO
    st_carry = min(st_carry, carry_total)
    lt_carry = carry_total - st_carry
    pref_cap_gain = min(lt_net, net_cap) if (lt_net > 0 and net_cap > 0) else ZERO
    # Schedule D lines 18 and 19, from 1099-DIV boxes 2b and 2d. Both only matter with a net gain.
    box_2d = (sum((d.box2d_collectibles_gain for d in divs), ZERO)
              + sum((t.box4b_rate_28_gain for t in trusts), ZERO))
    collectibles_net = box_2d - state.carryovers.long_term - pos(-st_net)
    rate_28 = rnd(pos(collectibles_net)) if pref_cap_gain > 0 and box_2d > 0 else ZERO
    box_2b = sum((d.box2b_unrecaptured_1250_gain for d in divs), ZERO) + (home["unrecaptured_1250"] if home else ZERO)
    box_2b += sold["unrecaptured_1250"]
    box_2b += sum((t.box4c_unrecaptured_1250_gain for t in trusts), ZERO)
    gain_1250 = rnd(pos(box_2b - pos(-collectibles_net if box_2d > 0 else ZERO))) if pref_cap_gain > 0 else ZERO
    if any(d.box2c_section_1202_gain for d in divs):
        warnings.append(
            "1099-DIV box 2c (qualified small business stock gain) may be partly excluded from income. That "
            f"exclusion is {NOT_MODELLED}, so the gain is taxed in full.")
    R["schedule_d"] = {
        "line_18_rate_28_gain": rate_28, "line_19_unrecaptured_1250_gain": gain_1250,
        "net_short_term": st_net, "net_long_term": lt_net, "net_capital_gain_or_loss": net_cap,
        "line_21_allowed_loss": -allowed_loss if allowed_loss else ZERO,
        "carryover_to_next_year": {"short_term": st_carry, "long_term": lt_carry},
        "gain_taxed_at_preferential_rates": pref_cap_gain,
    }
    if carry_total > 0:
        warnings.append(f"Capital loss carryover to {year + 1}: short-term {st_carry}, long-term {lt_carry}.")

    # ---- Schedule C ---------------------------------------------------------------
    sc_rows: list[dict[str, Any]] = []
    nec_attached: dict[str, Decimal] = {}
    implicit_nec: list[Form1099NEC] = []
    biz_ids = [b.id for b in state.schedule_c]
    for n in necs:
        target = n.business_id if n.business_id in biz_ids else None
        if target is None:
            if state.schedule_c:
                target = state.schedule_c[0].id
                if len(state.schedule_c) > 1:
                    warnings.append(
                        f"1099-NEC from '{n.payer}' is not linked to a business; attached to "
                        f"'{state.schedule_c[0].name}'. Set business_id to choose."
                    )
            else:
                implicit_nec.append(n)
                continue
        nec_attached[target] = nec_attached.get(target, ZERO) + n.box1_nonemployee_compensation

    ex_rules = rules["business"]

    def schedule_c_row(b: ScheduleCBusiness | None, extra_receipts: Decimal, owner: Owner, name: str) -> dict:
        gross = extra_receipts
        cogs = other_inc = ret = ZERO
        exp = ZERO
        home = ZERO
        veh = ZERO
        if b is not None:
            gross += b.gross_receipts
            ret, cogs, other_inc = b.returns_and_allowances, b.cost_of_goods_sold, b.other_income
            e = b.expenses
            exp = sum((getattr(e, f) for f in type(e).model_fields if f != "meals"), ZERO)
            exp += e.meals * ex_rules["meals_deductible_pct"]
            if b.vehicle.use_standard_mileage:
                veh = standard_mileage(b, rules)
                if e.car_and_truck_actual > 0 and b.vehicle.total_miles > 0:
                    warnings.append(f"'{b.name}': both actual car expenses and standard mileage entered.")
            gross_income = gross - ret + other_inc - cogs
            tentative = gross_income - exp - veh
            ho = b.home_office
            limit = pos(tentative)
            if ho.method == "simplified":
                home = min(
                    D(min(ho.square_feet, int(ex_rules["simplified_home_office_max_sqft"])))
                    * ex_rules["simplified_home_office_rate"], limit)
            elif ho.method == "actual":
                home = min(ho.actual_expenses + ho.operating_carryover + ho.depreciation_carryover, limit)
            carried = ho.operating_carryover + ho.depreciation_carryover
            if carried:
                left = (pos(ho.actual_expenses + carried - limit) if ho.method == "actual" else carried)
                if left:
                    warnings.append(f"'{b.name}': {rnd(left)} of home office expense carries past {year}"
                                    + ("." if ho.method == "actual" else
                                       "; it can only be deducted in a year you use actual expenses (Form 8829)."))
            net = tentative - home
        else:
            gross_income = gross
            net = gross
        return {
            "id": b.id if b else "implicit-1099-NEC", "name": name, "owner": owner,
            "nec_receipts": extra_receipts, "gross_income": rnd(gross_income), "expenses": rnd(exp + veh), "home_office": rnd(home),
            "net_profit": rnd(net),
            "b": b,
        }

    for b in state.schedule_c:
        sc_rows.append(schedule_c_row(b, nec_attached.get(b.id, ZERO), b.owner, b.name))
    for n in implicit_nec:
        sc_rows.append(schedule_c_row(None, n.box1_nonemployee_compensation, n.owner, f"1099-NEC {n.payer}"))
        warnings.append(f"1099-NEC from '{n.payer}' has no Schedule C; taxed as profit with no expenses. "
                        "Add a Schedule C business to deduct expenses.")
    for farm in state.schedule_f:                  # a farm counts like a business for SE tax, QBI and earned income
        expenses = sum((getattr(farm.expenses, f) for f in type(farm.expenses).model_fields), ZERO)
        sc_rows.append({"id": farm.id, "name": farm.name, "owner": farm.owner, "farm": True, "b": farm,
                        "gross_income": rnd(farm.gross_income), "expenses": rnd(expenses),
                        "net_profit": rnd(farm.gross_income - expenses)})
    sch_c_total = sum((r["net_profit"] for r in sc_rows), ZERO)

    # ---- Schedule SE (per person) ---------------------------------------------------
    ss = rules["social_security"]
    me = rules["medicare"]
    se = rules["self_employment"]
    se_detail: dict[str, Any] = {}
    material_income = (sum((w.box1_wages for w in state.w2s), ZERO) + sum((r["net_profit"] for r in sc_rows), ZERO)
                       + sum((k1_adj[k.id]["ordinary"] for k in k1s if k.material_participation), ZERO)
                       + sum((p["k"].guaranteed + (p["ordinary"] if p["k"].material_participation else ZERO)
                              for p in partners), ZERO))
    own_179 = sum((a["section_179"] for d in R["depreciation"].values() for a in d["assets"]), ZERO)
    k1_179 = _k1_section_179(k1s, k1_adj, partners, material_income, year, own_179, warnings)
    R["k1_section_179"] = [{**x, "allowed": rnd(x["allowed"]), "carried": rnd(x["carried"])} for x in k1_179]
    allowed_179 = {x["id"]: x["allowed"] for x in k1_179}
    for p in partners:
        if not p["k"].limited_partner:
            p["se"] -= allowed_179.get(p["k"].id, ZERO)

    se_tax_total = ZERO
    se_earnings_total = ZERO
    k1_se_total = sum((p["se"] for p in partners), ZERO)
    partner_half_se = ZERO                  # the part of half the tax that belongs to partnerships, not to a Schedule C
    for owner in (Owner.TAXPAYER, Owner.SPOUSE):
        own_rows = [r["net_profit"] for r in sc_rows if r["owner"] == owner]
        own_k1 = [p for p in partners if p["k"].owner == owner]
        profit = sum(own_rows, ZERO) + sum((p["se"] for p in own_k1), ZERO)
        earn = rnd(profit * se["earnings_factor"]) if profit > 0 else ZERO
        if earn < se["minimum_net_earnings"]:
            tax = ZERO
            earn_eff = ZERO
        else:
            earn_eff = earn
            room = pos(ss["wage_base"] - ss_wages_by_owner[owner])
            tax = rnd(min(earn, room) * ss["self_employed_rate"] + earn * me["self_employed_rate"])
        if profit != 0:
            se_detail[owner.value] = {"net_profit": profit, "net_se_earnings": earn_eff, "se_tax": tax}
            farm_profit = sum((r["net_profit"] for r in sc_rows if r["owner"] == owner and r.get("farm")), ZERO)
            if farm_profit:
                se_detail[owner.value]["farm_profit"] = farm_profit
            if own_k1:
                se_detail[owner.value]["from_partnerships"] = sum((p["se"] for p in own_k1), ZERO)
        gains = sum((pos(v) for v in own_rows), ZERO) + sum((pos(p["se"]) for p in own_k1), ZERO)
        for p in own_k1:
            p["half_se"] = tax * se["deductible_fraction"] * pos(p["se"]) / gains if gains else ZERO
            partner_half_se += p["half_se"]
        se_tax_total += tax
        se_earnings_total += earn_eff
    se_deduction = rnd(se_tax_total * se["deductible_fraction"])
    sc_se_deduction = pos(se_deduction - partner_half_se)

    # ---- Rentals and K-1 pass-through (Schedule E) -----------------------------------
    rental_rows = []
    for r in state.schedule_e:
        e = r.expenses
        net = r.rents_received + r.royalties_received - sum((getattr(e, f) for f in type(e).model_fields), ZERO)
        passive = not (r.real_estate_professional or r.royalties_received)      # royalties are portfolio income
        gone = passive and asset_books.disposed(r, year)     # section 469(g): sold outright, so all losses are allowed
        released = r.prior_unallowed_passive_loss if gone else ZERO
        rental_rows.append({"r": r, "net": net, "passive": passive and not gone, "released": released})
    nonpassive_e = sum((x["net"] - x["released"] for x in rental_rows if not x["passive"]), ZERO)
    k1_royalties = [(source, n, v) for source, group in (("1120s", [(k, k.box6_royalties) for k in k1s]),
                                                         ("1065", [(p["k"], p["k"].box7_royalties) for p in partners]))
                    for n, (_, v) in enumerate(group) if v]
    nonpassive_e += sum((v for _, _, v in k1_royalties), ZERO)
    royalty_income = (sum((v for _, _, v in k1_royalties), ZERO)          # investment income for NIIT and the EIC
                      + sum((x["net"] for x in rental_rows if x["r"].royalties_received), ZERO))
    # (key, net, rental real estate with active participation), one per passive activity
    passive_items = [(x["r"].id, x["net"], x["r"].active_participation) for x in rental_rows if x["passive"]]
    for k in k1s:
        ordinary = k1_adj[k.id]["ordinary"]
        rental_k1 = k.box2_net_rental_real_estate + k.box3_other_net_rental
        if k.material_participation:
            nonpassive_e += ordinary
        else:
            passive_items.append((f"{k.id}:ordinary", ordinary, False))
        passive_items.append((f"{k.id}:rental", rental_k1, False))
    for p in partners:
        k = p["k"]
        nonpassive_e += k.guaranteed
        if k.material_participation:
            nonpassive_e += p["ordinary"]
        else:
            passive_items.append((f"{k.id}:ordinary", p["ordinary"], False))
        passive_items.append((f"{k.id}:rental", p["rental"], k.rental_active_participation))
        passive_items.append((f"{k.id}:other-rental", p["other_rental"], False))
    nonpassive_e -= sum(allowed_179.values(), ZERO)
    trust_rows = []                             # estate and trust income: business and rentals passive, box 5 not
    for n, t in enumerate(trusts):
        passive_income = pos(t.box6_business_income + t.box7_rental_real_estate_income + t.box8_other_rental_income
                             - t.box9_deductions)
        if passive_income:
            passive_items.append((f"{t.id}:trust", passive_income, False))
        nonpassive_e += t.box5_other_portfolio_income
        royalty_income += t.box5_other_portfolio_income
        trust_rows.append({"index": n, "passive": rnd(passive_income), "other": rnd(t.box5_other_portfolio_income)})
    # Losses suspended in earlier years (Form 8582 lines 1c and 2c) go in with each activity's rental or ordinary row.
    prior_passive = {x["r"].id: x["r"].prior_unallowed_passive_loss for x in rental_rows}
    prior_passive |= {f"{k.id}:ordinary": k.prior_unallowed_passive_loss for k in k1s if not k.material_participation}
    prior_passive |= {f"{k.id}:rental": k.prior_unallowed_passive_loss for k in k1s if k.material_participation}
    prior_passive |= {f"{p['k'].id}:ordinary": p["k"].prior_unallowed_passive_loss for p in partners
                      if not p["k"].material_participation}
    prior_passive |= {f"{p['k'].id}:rental": p["k"].prior_unallowed_passive_loss for p in partners
                      if p["k"].material_participation}
    passive_items = [(key, net - prior_passive.get(key, ZERO), active) for key, net, active in passive_items]
    passive_net = sum((net for _, net, _ in passive_items), ZERO)

    # Earned income of each spouse, and the taxable part of any W-2 box 10 dependent care benefits (line 1e).
    earned_by_owner = {o: sum((w.box1_wages for w in state.w2s if w.owner == o), ZERO)
                       + sum((r["net_profit"] for r in sc_rows if r["owner"] == o), ZERO)
                       - se_detail.get(o.value, {}).get("se_tax", ZERO) / 2 for o in (Owner.TAXPAYER, Owner.SPOUSE)}
    care_benefits = dependent_care.benefits(state, rules, earned_by_owner, warnings)
    line_1e = care_benefits["26"] if care_benefits else ZERO
    w2_wages += line_1e
    uncollected = situations.uncollected_wages(state, rules, ss_wages_by_owner)    # Forms 4137 and 8919, lines 1c, 1g
    R["uncollected_wages"] = uncollected
    line_1c = sum((x["wages"] for x in uncollected if x["kind"] == "unreported_tips"), ZERO)
    line_1g = sum((x["wages"] for x in uncollected if x["kind"] == "misclassified_wages"), ZERO)
    w2_wages += line_1c + line_1g
    for x in uncollected:
        earned_by_owner[Owner(x["owner"])] += x["wages"]

    oi = state.other_income
    refund_taxable = year_end.state_refund_taxable(oi.state_refund, warnings)
    unemployment, winnings = rnd(oi.unemployment + stmt["unemployment"]), rnd(oi.gambling_winnings)
    excluded = foreign.exclusion(state, rules, year) if state.foreign_earned_income else []
    feie = sum((x["total"] for x in excluded), ZERO)                      # Schedule 1 line 8d, subtracted
    R["form_2555"] = excluded
    debt = situations.canceled_debt(state, warnings)
    R["form_982"] = debt
    misc_income = oi.other_income + stmt["other"] + unemployment + refund_taxable + winnings - feie + (debt["income"] if debt else ZERO)

    # income before passive result and adjustments, used for the $25k phase-out MAGI
    other_taxable_ira = rdist["ira_taxable"] + rdist["pension_taxable"]
    # Form 8582 modified AGI leaves out taxable Social Security (Instructions for Form 8582, line 6).
    base_income = (w2_wages + line_2b + line_3b + line_7 + other_taxable_ira
                   + misc_income + hsa_taxable + sch_c_total + nonpassive_e + other_gains)

    adj = state.adjustments
    # SEP / Solo 401(k) limits
    net_se_after_half = pos(sum((r["net_profit"] for r in sc_rows), ZERO) - sc_se_deduction)
    rt = rules["retirement"]
    deferral = min(adj.solo_401k_employee_deferral, rt["elective_deferral_limit"], net_se_after_half)
    employer = min(adj.sep_ira_contribution + adj.solo_401k_employer_contribution,
                   net_se_after_half * rt["sep_and_solo_employer_pct_of_net_se"])
    retirement_ded = rnd(min(deferral + employer, rt["section_415c_limit"], net_se_after_half))
    if retirement_ded < adj.sep_ira_contribution + adj.solo_401k_employee_deferral + adj.solo_401k_employer_contribution:
        warnings.append("SEP/Solo 401(k) deduction was limited by net self-employment income or plan limits.")
    # SE health insurance limited to earned income from the business(es)
    s_corp_wages = sum((w.box1_wages for w in state.w2s if w.is_s_corp_owner_wage), ZERO)
    health_limit = pos(net_se_after_half - retirement_ded) + s_corp_wages
    health_ded = rnd(min(adj.self_employed_health_insurance, health_limit))
    if health_ded < adj.self_employed_health_insurance:
        warnings.append("Self-employed health insurance deduction limited to earned income from the business.")
    other_adj = adj.hsa_deduction + hsa_deduction + adj.ira_deduction + adj.student_loan_interest + adj.other_adjustments
    trust_excess = sum((t.box11a_excess_deductions for t in trusts), ZERO)     # Schedule 1 line 24k
    other_adj += trust_excess
    total_adjustments = rnd(se_deduction + retirement_ded + health_ded + other_adj)

    # passive loss limitation (Form 8582, simplified)
    passive_allowed = passive_net
    passive_suspended = magi = ZERO
    passive_fraction: dict[str, Fraction] = {}        # part of each activity's loss allowed this year; 1 if not listed
    if passive_net < 0:
        pal = rules["passive_activity"]
        # Instructions for Form 8582: modified AGI also leaves out the IRA deduction.
        magi = base_income - (total_adjustments - rnd(adj.ira_deduction))
        allowance = pal["mfs_allowance"] if status == "mfs" else pal["rental_allowance"]
        allowance = pos(allowance - pal["phaseout_rate"] * pos(magi - pal["phaseout_start_magi"]))
        active_rental_loss = -sum((min(ZERO, net) for _, net, active in passive_items if active), ZERO)
        # Form 8582 line 4: the allowance covers no more than line 1d, active income netted against active losses.
        active_net_loss = pos(-sum((net for _, net, active in passive_items if active), ZERO))
        usable = min(-passive_net, allowance, active_net_loss)
        passive_allowed = -usable
        passive_suspended = -passive_net - usable
        if passive_suspended > 0:
            # Form 8582 Part VI: the special allowance is shared by the active-participation rental losses. Part VII: the
            # unallowed loss is shared by what is left of every loss.
            left = {key: Fraction(-net) * (1 - (Fraction(usable) / Fraction(active_rental_loss) if active and usable else 0))
                    for key, net, active in passive_items if net < 0}
            total_left = sum(left.values())
            passive_fraction = {key: 1 - Fraction(passive_suspended) * left[key] / total_left / Fraction(-net)
                                for key, net, _ in passive_items if net < 0}
            warnings.append(f"Passive activity losses of {rnd(passive_suspended)} are suspended (Form 8582) "
                            "and carry forward to next year; track them yourself.")
    sched_e_total = rnd(nonpassive_e + passive_allowed)
    # Activities are named by list and position, not by record id, so the same return always gives the same result.
    where = {x.id: (source, n) for source, rows in (("rental", state.schedule_e), ("1120s", k1s), ("1065", state.k1_1065),
                                                  ("1041", trusts))
             for n, x in enumerate(rows)}
    R["form_8582"] = {
        "activities": [{"source": where[key.split(":")[0]][0], "index": where[key.split(":")[0]][1],
                        "part": key.partition(":")[2], "net": rnd(net), "active": bool(active)} for key, net, active in passive_items if rnd(net)],
        "magi": rnd(magi) if passive_net < 0 else ZERO, "suspended": rnd(passive_suspended),
    }
    R["schedule_e"] = {
        "nonpassive_total": rnd(nonpassive_e), "passive_net_before_limit": rnd(passive_net),
        "passive_allowed": rnd(passive_allowed), "passive_suspended": rnd(passive_suspended),
        "rentals": [{"id": x["r"].id, "property": x["r"].property_description, "net": rnd(x["net"]),
                     # what is deductible after the passive loss limit (Form 8582)
                     "allowed": rnd(x["net"] * passive_fraction.get(x["r"].id, 1).numerator
                                    / passive_fraction.get(x["r"].id, 1).denominator - x["released"])}
                    for x in rental_rows],
    }
    # Schedule E Part II: what each K-1 puts on the return, after basis and passive loss limits.
    def k1_item(source: str, n: int, part: str, net: Decimal, key: str | None) -> dict[str, Any]:
        share = passive_fraction.get(key, Fraction(1)) if key else Fraction(1)
        return {"source": source, "index": n, "part": part, "passive": key is not None, "net": rnd(net),
                "allowed": rnd(net * share.numerator / share.denominator)}

    pass_through = []
    for n, k in enumerate(k1s):
        ordinary, material = k1_adj[k.id]["ordinary"], k.material_participation
        pass_through.append(k1_item("1120s", n, "ordinary", ordinary, None if material else f"{k.id}:ordinary"))
        pass_through.append(k1_item("1120s", n, "rental", k.box2_net_rental_real_estate + k.box3_other_net_rental,
                                    f"{k.id}:rental"))
    for n, p in enumerate(partners):
        k = p["k"]
        pass_through.append(k1_item("1065", n, "guaranteed", k.guaranteed, None))
        pass_through.append(k1_item("1065", n, "ordinary", p["ordinary"],
                                    None if k.material_participation else f"{k.id}:ordinary"))
        pass_through.append(k1_item("1065", n, "rental", p["rental"], f"{k.id}:rental"))
        pass_through.append(k1_item("1065", n, "other-rental", p["other_rental"], f"{k.id}:other-rental"))
    pass_through += [{"source": x["source"], "index": x["index"], "part": "section_179", "passive": False,
                      "net": -rnd(x["allowed"]), "allowed": -rnd(x["allowed"])} for x in k1_179]
    R["schedule_e"]["pass_through"] = [x for x in pass_through if x["net"]]
    R["schedule_e"]["trusts"] = [x for x in trust_rows if x["passive"] or x["other"]]
    R["schedule_e"]["k1_royalties"] = [{"source": a, "index": n, "amount": rnd(v)} for a, n, v in k1_royalties]

    # ---- Income lines -------------------------------------------------------------------
    line_1a = rnd(w2_wages - line_1e - line_1c - line_1g)
    line_1z = line_1a + line_1c + line_1e + line_1g
    f8606 = situations.ira_basis(state, warnings)
    R["form_8606"] = f8606
    rdist["ira_taxable"] = max(ZERO, rdist["ira_taxable"] - sum((x["nontaxable"] for x in f8606), ZERO))
    line_4a = rnd(rdist["ira_gross"])
    line_4b = rnd(rdist["ira_taxable"])
    line_5a = rnd(rdist["pension_gross"])
    line_5b = rnd(rdist["pension_taxable"])
    line_8 = rnd(sch_c_total + sched_e_total + misc_income + hsa_taxable + other_gains)   # Schedule 1 line 10
    line_6a = ss_benefits
    line_6b = rnd(state.other_income.social_security_taxable)

    # ---- Traditional IRA deduction (needs income, so it is added to the adjustments here) ----
    compensation = {}
    for owner in (Owner.TAXPAYER, Owner.SPOUSE):
        wages = sum((w.box1_wages for w in state.w2s if w.owner == owner), ZERO)
        profit = sum((r["net_profit"] for r in sc_rows if r["owner"] == owner), ZERO)
        half_se = se_detail.get(owner.value, {}).get("se_tax", ZERO) * se["deductible_fraction"]
        plan = retirement_ded if any(b.owner == owner for b in (*state.schedule_c, *state.schedule_f)) else ZERO
        compensation[owner] = wages + pos(profit - half_se - plan)
    ira_magi = (line_1z + line_2b + line_3b + line_4b + line_5b + line_6b + line_7 + line_8
                - (total_adjustments - rnd(adj.student_loan_interest) - rnd(adj.ira_deduction)))
    ira_rows = _ira_deduction(state, rules, status, ira_magi, compensation, warnings)
    ira_computed = sum((x["deduction"] for x in ira_rows), ZERO)
    total_adjustments += ira_computed
    other_adj += ira_computed
    ss_sheet = None
    if ssas:
        ss_sheet = social_security_worksheet(
            line_6a, line_1z + line_2b + line_3b + line_4b + line_5b + line_7 + line_8, line_2a,
            total_adjustments - rnd(adj.student_loan_interest), status, prof.lived_apart_from_spouse_all_year, rules)
        line_6b = ss_sheet["line_19"]
        if any(f.includes_prior_year_lump_sum.value == "yes" for f in ssas):
            warnings.append(
                "Social Security box 3 includes benefits for an earlier year. The lump-sum election is "
                f"{NOT_MODELLED}. It can only lower the taxable amount; it needs your earlier-year returns "
                "(Pub. 915 Worksheets 2-4).")
        if ss_withheld > 0 and state.payments.other_federal_withholding > 0:
            warnings.append(
                "SSA-1099 box 6 withholding is already counted on line 25b. Make sure it is not also in "
                "payments.other_federal_withholding.")
        if adj.ira_deduction > 0 and any(w.box13_retirement_plan for w in state.w2s):
            warnings.append(
                "With Social Security benefits, an IRA deduction and a workplace retirement plan, the IRS uses the "
                f"Pub. 590-A worksheets to work out the deduction and the taxable benefits together. That is {NOT_MODELLED}.")
    line_9 = line_1z + line_2b + line_3b + line_4b + line_5b + line_6b + line_7 + line_8
    if adj.student_loan_interest and adj.student_loan_interest_paid:
        raise IncompleteReturnError(
            "Both student_loan_interest (already limited) and student_loan_interest_paid are entered. Keep only "
            "student_loan_interest_paid.")
    sl_computed = new_deductions.student_loan_interest(
        adj.student_loan_interest_paid, line_9 - (total_adjustments - rnd(adj.student_loan_interest)), status,
        prof.can_be_claimed_as_dependent, rules, warnings)
    total_adjustments += sl_computed
    other_adj += sl_computed
    line_10 = total_adjustments
    line_11 = line_9 - line_10          # AGI (may be negative)
    agi = line_11

    # ---- Deductions ------------------------------------------------------------------------
    sd = rules["standard_deduction"][status]
    add = rules["additional_standard_deduction"]["unmarried" if status in ("single", "hoh") else "married"]
    n_extra = 0
    tp_age = (year - prof.taxpayer_birth_year) if prof.taxpayer_birth_year else None
    sp_age = (year - prof.spouse_birth_year) if prof.spouse_birth_year else None
    n_seniors = 0
    if tp_age is not None and tp_age >= 65:
        n_extra += 1
        n_seniors += 1
    if prof.taxpayer_blind:
        n_extra += 1
    if status == "mfj":
        if sp_age is not None and sp_age >= 65:
            n_extra += 1
            n_seniors += 1
        if prof.spouse_blind:
            n_extra += 1
    standard = sd + add * n_extra
    if prof.can_be_claimed_as_dependent:
        dd = rules["dependent_standard_deduction"]
        earned = line_1z + pos(sch_c_total + k1_se_total - se_deduction)
        standard = min(standard, max(dd["minimum"], earned + dd["earned_income_addon"]))
    standard = rnd(standard)

    itemized_total = ZERO
    sched_a: dict[str, Any] | None = None
    k1_charity = sum((p["charity"] for p in partners), ZERO)
    gambling_ded = rnd(min(oi.gambling_losses * rules["gambling"]["loss_share"], oi.gambling_winnings))
    it = state.itemized or (ItemizedDeductions() if k1_charity or gambling_ded else None)
    charity_cash = (it.charity_cash if it else ZERO) + k1_charity
    if it is not None:
        sr = rules["salt"]
        salt_cap = pos(sr["cap"] - sr["phaseout_rate"] * pos(agi - sr["phaseout_threshold"]))
        salt_floor = sr["floor"]
        if status == "mfs":
            f = sr["mfs_factor"]
            salt_cap = pos(sr["cap"] * f - sr["phaseout_rate"] * pos(agi - sr["phaseout_threshold"] * f))
            salt_floor = sr["floor"] * f
        salt_cap = max(salt_cap, salt_floor)
        salt_paid = it.state_local_income_or_sales_tax + it.real_estate_taxes + it.personal_property_taxes
        salt_ded = min(salt_paid, salt_cap)
        medical = pos(it.medical_and_dental - rules["medical"]["agi_floor_pct"] * pos(agi))
        ch = rules["charity"]
        charity = min(charity_cash + it.charity_noncash, ch["agi_limit_pct"] * pos(agi))
        charity = pos(charity - ch["itemizer_floor_pct"] * pos(agi))
        itemized_total = rnd(medical + salt_ded + it.home_mortgage_interest + it.investment_interest
                             + charity + it.casualty_loss_disaster + it.other_itemized + gambling_ded)
        sched_a = {"medical_after_floor": rnd(medical), "salt_paid": rnd(salt_paid), "salt_cap": rnd(salt_cap),
                   "salt_deductible": rnd(salt_ded), "mortgage_interest": rnd(it.home_mortgage_interest),
                   "investment_interest": rnd(it.investment_interest), "charity_after_floor": rnd(charity),
                   "casualty_and_other": rnd(it.casualty_loss_disaster + it.other_itemized + gambling_ded),
                   "gambling_losses": gambling_ded,
                   "total": itemized_total}
    use_itemized = itemized_total > standard
    line_12e = itemized_total if use_itemized else standard
    R["schedule_a"] = sched_a
    R["deduction_method"] = "itemized" if use_itemized else "standard"
    R["standard_deduction_amount"] = standard

    # line 13a: Schedule 1-A additional deductions. The senior part is here; tips, overtime and car loan are below.
    line_13a = ZERO
    sr_rules = rules["senior_deduction"]
    if n_seniors and (status != "mfs" or sr_rules["allowed_for_mfs"]):
        thr = sr_rules["phaseout_threshold"].get(status, sr_rules["phaseout_threshold"]["default"])
        senior = pos(sr_rules["amount_per_person"] * n_seniors - sr_rules["phaseout_rate"] * pos(agi - thr))
        line_13a += rnd(senior)
    senior_part = line_13a
    one_a = new_deductions.schedule_1a(
        state, rules, status, agi, sum((pos(r["net_profit"]) for r in sc_rows), ZERO),
        [r["name"] for r in sc_rows if r["b"] is not None and r["b"].is_sstb], warnings)
    one_a["senior"] = senior_part
    line_13a += one_a["total"]
    one_a["total"] = line_13a
    # line 12f: cash charity deduction for non-itemizers (its own line on the 2026 form, not part of Schedule 1-A)
    line_12f = ZERO
    if not use_itemized and it is not None:
        cap_c = rules["charity"]["non_itemizer_cash_max"][status]
        line_12f += rnd(min(charity_cash, cap_c))
    ti_before_qbi = pos(agi - line_12e - line_12f - line_13a)

    # ---- QBI (Section 199A) ------------------------------------------------------------------
    q = rules["qbi"]
    thr = q["threshold"][status]
    rng = q["phase_in_range"][status]
    sc_positive = sum((pos(r["net_profit"]) for r in sc_rows), ZERO)
    share_den = sc_positive if sc_positive > 0 else D(1)
    sc_adjust_pool = sc_se_deduction + retirement_ded + health_ded

    def after_passive_limit(qbi: Decimal, key: str) -> Decimal:
        """A loss suspended by the passive rules (section 469) is not in QBI until the year it is allowed; a partly allowed
        loss counts in proportion (Treas. Reg. 1.199A-3(b)(1)(iv); Instructions for Form 8995)."""
        f = passive_fraction.get(key, Fraction(1))
        return qbi if qbi >= 0 or f == 1 else qbi * D(f.numerator) / D(f.denominator)

    items: list[dict[str, Any]] = []
    for r in sc_rows:
        b = r["b"]
        np_ = r["net_profit"]
        alloc = (pos(np_) / share_den) * sc_adjust_pool if np_ > 0 else ZERO
        items.append({"name": r["name"], "qbi": np_ - alloc + sold["by_business"].get(r["id"], ZERO), "wages": b.qbi_w2_wages if b else ZERO,
                      "ubia": b.qbi_ubia if b else ZERO, "sstb": b.is_sstb if b else False,
                      "active": (b.material_participation if b else True)})
    for x in rental_rows:
        if x["r"].qbi_trade_or_business:
            items.append({"name": x["r"].property_description, "qbi": after_passive_limit(x["net"], x["r"].id),
                          "wages": x["r"].qbi_w2_wages,
                          "ubia": x["r"].qbi_ubia, "sstb": False, "active": False})
    for k in k1s:
        qbi = after_passive_limit(k1_adj[k.id]["ordinary"], f"{k.id}:ordinary")
        if k.qbi_override is not None:
            # A loss suspended by the basis limit (section 1366(d)) is not in QBI until the year it is allowed; a partly
            # allowed loss counts in proportion (Treas. Reg. 1.199A-3(b)(1)(iv)).
            qbi = k.qbi_override - k.qbi_from_rentals
            if qbi < 0:
                qbi *= k1_adj[k.id]["allowed_fraction"]
            qbi = after_passive_limit(qbi, f"{k.id}:ordinary")
            qbi += after_passive_limit(k.qbi_from_rentals, f"{k.id}:rental")
        qbi -= allowed_179.get(k.id, ZERO)
        items.append({"name": k.label, "qbi": qbi, "wages": k.w2_wages, "ubia": k.ubia,
                      "sstb": k.is_sstb, "active": k.material_participation})
    for p in partners:
        k = p["k"]
        qbi = (k.box1_ordinary_business_income if k.qbi_override is None else k.qbi_override) - k.qbi_from_rentals
        if qbi < 0:
            qbi = after_passive_limit(qbi * p["fraction"], f"{k.id}:ordinary")
        elif not k.limited_partner and p["se"] > 0:
            # Half of self-employment tax lowers QBI only for the profit share; guaranteed payments are not QBI.
            qbi -= p["half_se"] * pos(p["ordinary"]) / (pos(p["ordinary"]) + k.guaranteed)
        rental_qbi = k.qbi_from_rentals * (p["fraction"] if k.qbi_from_rentals < 0 else 1)
        qbi += after_passive_limit(rental_qbi, f"{k.id}:rental")
        qbi -= allowed_179.get(k.id, ZERO)
        items.append({"name": k.label, "qbi": qbi, "wages": k.w2_wages, "ubia": k.ubia,
                      "sstb": k.is_sstb, "active": k.material_participation})

    for t in trusts:
        if t.qbi_income:
            items.append({"name": t.label, "qbi": t.qbi_income, "wages": t.w2_wages, "ubia": t.ubia, "sstb": False,
                          "active": False})

    reit = sum((d.box5_section_199a_dividends for d in divs), ZERO)
    qbi_ded = ZERO
    qbi_detail: list[dict[str, Any]] = []
    qbi_loss_in = state.carryovers.qbi_loss
    if qbi_loss_in:
        items.append({"name": "Loss carried from 2025", "qbi": -qbi_loss_in, "wages": ZERO, "ubia": ZERO,
                      "sstb": False, "active": False})
    qbi_loss_out = ZERO
    if items or reit:
        pos_total = sum((pos(i["qbi"]) for i in items), ZERO)
        neg_total = sum((min(ZERO, i["qbi"]) for i in items), ZERO)
        net_total = pos_total + neg_total
        scale = (net_total / pos_total) if (pos_total > 0 and net_total > 0) else ZERO
        if pos_total > 0 and net_total <= 0:
            warnings.append("Net QBI is negative; the loss carries to next year's 199A computation.")
        qbi_loss_out = rnd(pos(-net_total))
        if ti_before_qbi <= thr:
            pct = ZERO
        elif ti_before_qbi >= thr + rng:
            pct = D(1)
        else:
            pct = (ti_before_qbi - thr) / rng
        total_component = ZERO
        for i in items:
            if i["qbi"] <= 0 or scale == 0:
                continue
            qbi_amt, wages, ubia = i["qbi"] * scale, i["wages"], i["ubia"]
            if i["sstb"] and pct > 0:
                app = D(1) - pct
                qbi_amt, wages, ubia = qbi_amt * app, wages * app, ubia * app
            tentative = qbi_amt * q["rate"]
            limit = max(wages * q["wage_limit_pct"],
                        wages * q["wage_ubia_limit_wage_pct"] + ubia * q["wage_ubia_limit_ubia_pct"])
            if pct == 0 or tentative <= limit:
                comp = tentative
            else:
                comp = tentative - pct * (tentative - limit)
            total_component += comp
            qbi_detail.append({"business": i["name"], "qbi": rnd(qbi_amt), "tentative_20pct": rnd(tentative),
                               "wage_ubia_limit": rnd(limit), "deduction": rnd(comp), "wages": rnd(wages),
                               "ubia": rnd(ubia)})
        # A service business counts only to the extent it is still a qualified business at this income (199A(d)(3)).
        active_qbi = sum((i["qbi"] * (D(1) - pct if i["sstb"] else D(1))
                          for i in items if i["active"] and i["qbi"] > 0), ZERO)
        total_component += reit * q["reit_ptp_rate"]
        cap_pref = pref_cap_gain + line_3a
        overall_cap = q["rate"] * pos(ti_before_qbi - cap_pref)
        qbi_ded = rnd(min(total_component, overall_cap))
        if active_qbi >= q["minimum_deduction_qbi_floor"]:      # 199A(i): applied last, after the income limit
            qbi_ded = max(qbi_ded, rnd(q["minimum_deduction"]))
        R["form_8995"] = {"taxable_income_before_qbi": ti_before_qbi, "phase_in_pct": pct,
                          "businesses": qbi_detail, "reit_ptp_component": rnd(reit * q["reit_ptp_rate"]),
                          "sum_of_components": rnd(total_component), "income_limit": rnd(overall_cap),
                          # What the forms themselves need: every business before netting, and the income limit's parts.
                          "all_businesses": [{"business": i["name"], "qbi": rnd(i["qbi"]), "sstb": i["sstb"]}
                                             for i in items if rnd(i["qbi"])],
                          "reit_dividends": rnd(reit), "capital_gain": rnd(cap_pref),
                          "active_qbi": rnd(active_qbi), "threshold": rnd(thr), "phase_in_range": rnd(rng)}
    line_13b = qbi_ded
    # IRC 68 from 2026: itemized deductions are cut by 2/37 of the part that would otherwise save tax at 37%.
    if use_itemized:
        top = rules["brackets"][status][-2]["up_to"]          # where the 37% bracket starts
        over_top = pos(agi - line_13a - line_13b - top)
        cut = rnd(min(itemized_total, over_top) * D(2) / D(37))
        if cut:
            line_12e = itemized_total - cut
            sched_a |= {"limitation": cut, "total": line_12e}
            R["schedule_a"] = sched_a
            ti_before_qbi = pos(agi - line_12e - line_12f - line_13a)
    line_14 = line_12e + line_12f + line_13a + line_13b
    line_15 = pos(line_11 - line_14)

    # ---- Tax (line 16) -----------------------------------------------------------------------------
    pref_total = pref_cap_gain + line_3a
    qd = qdcg_tax(line_15, pref_total, status, rules)
    line_16 = qd["tax"]
    R["schedule_d_tax_worksheet"] = None
    if rate_28 > 0 or gain_1250 > 0:
        sheet = schedule_d_tax(line_15, line_3a, pref_cap_gain, gain_1250, rate_28, status, rules)
        R["schedule_d_tax_worksheet"] = sheet
        line_16 = sheet["tax"]
    if feie and line_15 > 0:          # Foreign Earned Income Tax Worksheet: the rest is taxed at the rates above
        stacked = (schedule_d_tax(line_15 + feie, line_3a, pref_cap_gain, gain_1250, rate_28, status, rules)
                   if rate_28 > 0 or gain_1250 > 0 else qdcg_tax(line_15 + feie, pref_total, status, rules))
        line_16 = stacked["tax"] - regular_tax(feie, rules["brackets"][status], rules)
    R["qdcg_worksheet"] = qd

    # ---- Other taxes: SE, Additional Medicare, NIIT -------------------------------------------------------
    am = rules["additional_medicare"]
    am_thr = am["threshold"][status]
    medicare_wages += sum((x["wages"] for x in uncollected), ZERO)
    am_wages_tax = rnd(am["rate"] * pos(medicare_wages - am_thr))
    am_se_tax = rnd(am["rate"] * pos(se_earnings_total - pos(am_thr - medicare_wages)))
    add_medicare = am_wages_tax + am_se_tax
    add_medicare_withheld = pos(medicare_withheld - rnd(medicare_wages * rules["medicare"]["employee_rate"]))

    nr = rules["niit"]
    nii = (line_2b + line_3b + line_7 - min(business_1231, pos(line_7)) + rnd(sold["rental_ordinary"])     # gain on a business's own property
           + royalty_income
           + (rnd(passive_allowed) if passive_allowed != 0 else ZERO))
    nii = pos(nii)
    niit_excess = pos(agi - nr["threshold"][status])
    niit = rnd(nr["rate"] * min(nii, niit_excess))

    # ---- Credits ---------------------------------------------------------------------------------------------
    ptc = premium_credit.premium_credit(state, rules, agi=agi, tax_exempt_interest=line_2a,
                                        untaxed_social_security=pos(line_6a - line_6b), warnings=warnings)
    line_17 = ptc["repayment"]                # Schedule 2 line 1a; AMT is not modelled
    line_18 = line_16 + line_17
    # Foreign tax on 1099-INT / 1099-DIV (Schedule 3 line 1). It comes off before the child tax credit.
    foreign_tax = sum((i.box6_foreign_tax_paid for i in ints), ZERO) + sum((d.box7_foreign_tax_paid for d in divs), ZERO)
    foreign_tax += sum((t.box14b_foreign_tax for t in trusts), ZERO)
    ftc_limit = rules["foreign_tax_credit"]["no_form_1116_limit"]["mfj" if status == "mfj" else "default"]
    line_20 = ZERO
    f1116 = foreign.credit_1116(state, tax=line_18, taxable_income=line_15, gross_income=line_9,
                                deductions=line_14, statement_tax=foreign_tax)
    R["form_1116"] = f1116
    if f1116:
        line_20 = f1116["credit"]
        for row in f1116["categories"]:
            if row["carryover_out"]:
                warnings.append(f"Foreign tax of {_money(row['carryover_out'])} ({row['category']}) is over the limit. "
                                "It carries forward 10 years (Form 1116); keep the figure for next year.")
    elif foreign_tax > ftc_limit:
        warnings.append(
            f"Foreign tax paid of {_money(foreign_tax)} is over the {_money(ftc_limit)} that can be claimed without "
            "Form 1116. Enter your foreign income with `update_other_inputs` (foreign_tax) to get the credit; "
            "no credit is included yet, so the tax shown may be too high.")
    elif foreign_tax > 0:
        line_20 = min(rnd(foreign_tax), line_18)
        warnings.append(
            "Foreign tax credit taken without Form 1116. This needs all your foreign income to be passive and shown "
            "on 1099s, and dividend stock held at least 16 days around the ex-dividend date. Unused foreign tax "
            "cannot be carried to another year.")
    care = dependent_care.credit(state, rules, earned_by_owner, care_benefits, agi=agi,
                                 tax_limit=line_18 - line_20, warnings=warnings)
    foreign_credit, line_20 = line_20, line_20 + care["credit"]
    study = credits.education(state, rules, agi=agi, tax_limit=line_18 - line_20, warnings=warnings)
    line_20 += study["nonrefundable"]
    saver = credits.savers(state, rules, agi=agi, tax_limit=line_18 - line_20, warnings=warnings)
    line_20 += saver["credit"]
    elderly = situations.elderly_credit(state, rules, agi=agi, tax=line_18 - line_20,
                                        nontaxable_benefits=pos(line_6a - line_6b))
    line_20 += elderly
    line_29 = study["refundable"]
    ctc = rules["child_tax_credit"]
    kids = [d for d in prof.dependents
            if (year - d.birth_year) <= ctc["child_max_age"] and d.has_valid_ssn]
    others = len(prof.dependents) - len(kids)
    ctc_gross = ctc["per_child"] * len(kids)
    odc_gross = ctc["other_dependent_credit"] * others
    ph_thr = ctc["phaseout_threshold"].get(status, ctc["phaseout_threshold"]["default"])
    reduction = D(math.ceil(pos(agi - ph_thr) / 1000)) * ctc["phaseout_per_1000"] if agi > ph_thr else ZERO
    ctc_after = pos(ctc_gross + odc_gross - reduction)
    line_19 = min(ctc_after, line_18 - line_20)
    adopted = situations.adoption(state, rules, agi, warnings)
    adoption_used = min(adopted["nonrefundable"], pos(line_18 - line_20 - line_19)) if adopted else ZERO
    if adopted and adopted["nonrefundable"] > adoption_used:
        warnings.append(f"Adoption credit of {_money(adopted['nonrefundable'] - adoption_used)} is more than the tax; "
                        "it carries forward 5 years.")
    charger = situations.charger_credit(state, rules, line_18 - line_20 - line_19 - adoption_used, warnings)
    line_20 += adoption_used + charger
    line_30 = adopted["refundable"] if adopted else ZERO
    R["other_credits"] = {"adoption": adoption_used, "elderly": elderly, "charger": charger,
                          "adoption_refundable": line_30}
    unused_credit = pos(ctc_after - line_19)      # Schedule 8812 line 16a: includes unused other-dependent credit
    earned_income = pos(line_1z + sch_c_total + k1_se_total - se_deduction)
    actc = rnd(min(unused_credit, ctc["refundable_max_per_child"] * len(kids),
                   ctc["refundable_rate"] * pos(earned_income - ctc["refundable_earned_income_floor"])))
    line_21 = line_19 + line_20
    line_22 = pos(line_18 - line_21)
    schedule_2_line_8 = rdist["additional_tax"]
    household = situations.household_tax(state, rules, warnings)
    R["schedule_h"] = household
    household_total = household["total"] if household else ZERO
    uncollected_tax = sum((x["tax"] for x in uncollected), ZERO)
    line_23 = (se_tax_total + add_medicare + niit + schedule_2_line_8 + hsa_additional_tax + household_total
               + uncollected_tax)
    line_24a = line_22 + line_23
    line_24c = line_24a      # 24b (Form 1062, farmland-sale installment election) is not modelled

    # ---- Payments ------------------------------------------------------------------------------------------------
    withheld_1099 = (sum((i.box4_federal_withheld for i in ints), ZERO)
                     + sum((d.box4_federal_withheld for d in divs), ZERO)
                     + sum((t.box4_federal_withheld for t in bs), ZERO)
                     + sum((n.box4_federal_withheld for n in necs), ZERO)
                     + rdist["withheld"] + ss_withheld + stmt["withheld"])
    line_25a = rnd(w2_withheld)
    line_25b = rnd(withheld_1099)
    line_25c = rnd(add_medicare_withheld + state.payments.other_federal_withholding
                   + sum((t.box13b_backup_withholding for t in trusts), ZERO))
    line_25d = line_25a + line_25b + line_25c
    line_26 = rnd(state.payments.estimated_tax_payments + state.payments.prior_year_overpayment_applied
                  + sum((t.box13a_estimated_tax for t in trusts), ZERO))
    investment_income = pos(line_2a + line_2b + line_3b + pos(pos(line_7) - business_1231) + pos(rnd(sold["rental_ordinary"])) + pos(rnd(passive_allowed))
                            + pos(rnd(royalty_income)))
    if feie:
        actc = ZERO                                  # section 24(d)(3): no additional child tax credit with Form 2555
        line_28 = ZERO
    eitc = compute_eitc(state, rules, status, agi=agi, earned_income=earned_income,
                        investment_income=investment_income, warnings=warnings)
    line_27 = ZERO if feie else eitc["credit"]       # section 32(c)(1)(C)
    line_28 = actc
    excess_ss = excess_social_security(state.w2s, rules, warnings)     # Schedule 3 line 11
    line_31 = ptc["net"] + excess_ss                                     # Schedule 3 line 15
    line_32a = line_27 + line_28 + line_29 + line_30 + line_31
    line_32c = line_32a               # assumes line 32b (Schedule 3-A) is zero; see the warning below
    if line_27 + line_28 > 0:           # line 31 does not call for Schedule 3-A
        warnings.append(
            f"Schedule 3-A is required because the return claims a refundable credit of {_money(line_27 + line_28)} "
            "(lines 27a and 28). "
            "ArcaTax does not complete it and assumes line 32b is zero. Schedule 3-A asks whether you or your spouse "
            "is a U.S. citizen, U.S. national or qualified alien, and whether you want the benefit. If its result "
            "for line 32b is not zero, your total payments and refund are lower than shown here.")
    line_33 = line_25d + line_26 + line_32c
    line_34 = pos(line_33 - line_24c)
    line_37 = pos(line_24c - line_33)
    penalty = year_end.underpayment_penalty(
        state, rules, status, line_24c - line_27 - line_28 - line_29 - ptc["net"], line_25d + excess_ss, warnings)
    line_38 = penalty["penalty"]
    if line_38:       # the penalty comes out of a refund first, otherwise it is added to what is owed
        net = line_33 - line_24c - line_38
        line_34, line_37 = pos(net), pos(-net)

    R.update({
        "line_1a": line_1a, "line_1e": line_1e, "line_1z": line_1z, "line_2a": line_2a, "line_2b": line_2b,
        "line_3a": line_3a, "line_3b": line_3b, "line_4a": line_4a, "line_4b": line_4b,
        "line_5a": line_5a, "line_5b": line_5b, "line_6a": line_6a, "line_6b": line_6b,
        "line_7": line_7, "line_8": line_8, "line_9": line_9, "line_10": line_10, "line_11": line_11,
        "line_12e": line_12e, "line_12f": line_12f, "line_13a": line_13a, "line_13b": line_13b, "line_14": line_14,
        "line_15": line_15, "line_16": line_16, "line_17": line_17, "line_18": line_18,
        "line_19": line_19, "line_20": line_20, "line_21": line_21, "line_22": line_22,
        "line_23": line_23, "line_24a": line_24a, "line_24c": line_24c, "line_25a": line_25a, "line_25b": line_25b,
        "line_25c": line_25c, "line_25d": line_25d, "line_26": line_26, "line_27": line_27,
        "line_28": line_28, "line_29": line_29, "line_30": line_30, "line_31": line_31, "line_32a": line_32a, "line_32c": line_32c, "line_33": line_33, "line_34": line_34, "line_35a": line_34,
        "line_36": ZERO, "line_37": line_37, "line_38": line_38,
    })
    R["schedule_1a"] = one_a
    R["schedule_1_income"] = {"taxable_state_refund": refund_taxable, "unemployment": unemployment,
                              "gambling_winnings": winnings, "other": rnd(oi.other_income) + stmt["other"]}
    R["form_2210"] = penalty
    R["amt_screen"] = year_end.amt_screen(
        state, rules, status, taxable_income=line_15, standard_used=not use_itemized, standard=standard,
        salt_deducted=sched_a["salt_deductible"] if sched_a else ZERO, preferential=min(pref_total, line_15),
        regular_tax=line_16, preferential_tax=pos(line_16 - regular_tax(
            qd["ordinary_taxable_income"], rules["brackets"][status], rules)), warnings=warnings)
    R["kiddie_tax_flag"] = year_end.kiddie_tax_flag(
        state, rules, line_2b + line_3b + pos(line_7) + pos(rnd(royalty_income)) + unemployment + line_4b + line_5b,
        warnings)
    R["estimates_next_year"] = year_end.next_year_estimates(
        rules, status, tax=pos(line_24c - line_27 - line_28 - line_29 - ptc["net"]), agi=agi, withholding=line_25d)
    R["amendment"] = year_end.amendment(
        state.filed_return, agi=agi, deductions=line_14, taxable_income=line_15, total_tax=line_24a,
        total_payments=line_33)
    passive_left = []
    for key, net, _ in passive_items:
        share = passive_fraction.get(key, Fraction(1))
        if net < 0 and share < 1:
            source, n = where[key.split(":")[0]]
            lost = Fraction(-net) * (1 - share)
            passive_left.append({"source": source, "index": n, "part": key.partition(":")[2],
                                 "amount": rnd(D(lost.numerator) / D(lost.denominator))})
    charity_given = charity_cash + (it.charity_noncash if it else ZERO)
    R["carryforwards_to_next_year"] = {
        "capital_loss_short_term": st_carry, "capital_loss_long_term": lt_carry,
        "passive_losses": passive_left,
        "s_corp_basis_losses": [{"index": n, "amount": rnd(k1_adj[k.id]["suspended"])}
                                for n, k in enumerate(k1s) if k1_adj[k.id]["suspended"]],
        "partnership_basis_losses": [
            {"label": p["k"].label, "fraction_not_allowed": (D(1) - p["fraction"]).quantize(D("0.0001"))}
            for p in partners if p["fraction"] < 1],
        "qbi_loss": qbi_loss_out,
        "charity_over_limit": rnd(pos(charity_given - rules["charity"]["agi_limit_pct"] * pos(agi)))
        if use_itemized else ZERO,
    }

    printed = [{k: v for k, v in r.items() if k not in ("b", "owner", "farm")} | {"owner": r["owner"].value}
               for r in sc_rows]
    R["schedule_c"] = [x for x, r in zip(printed, sc_rows) if not r.get("farm")]
    R["schedule_f"] = [x for x, r in zip(printed, sc_rows) if r.get("farm")]
    R["schedule_se"] = {"by_person": se_detail, "total_se_tax": se_tax_total, "deduction_half": se_deduction}
    R["schedule_1_adjustments"] = {"student_loan": rnd(adj.student_loan_interest) + sl_computed,
                                   "se_tax_deduction": se_deduction, "sep_solo_401k": retirement_ded,
                                   "self_employed_health_insurance": health_ded,
                                   "hsa_ira_other": rnd(other_adj), "trust_excess_deductions": rnd(trust_excess),
                                   "ira": rnd(adj.ira_deduction) + ira_computed, "total": total_adjustments}
    R["partnerships"] = [{
        "id": p["k"].id, "label": p["k"].label, "material_participation": p["k"].material_participation,
        "ordinary": rnd(p["ordinary"]), "guaranteed_payments": rnd(p["k"].guaranteed),
        "rental": rnd(p["rental"] + p["other_rental"]), "short_term": rnd(p["short"]), "long_term": rnd(p["long"]),
        "charity": rnd(p["charity"]), "self_employment": rnd(p["se"]), "gain_over_basis": rnd(p["gain"]),
    } for p in partners]
    R["form_7203"] = form_7203
    R["form_2441"] = care
    R["form_5329"] = rdist["form_5329"]
    R["form_8962"] = ptc
    R["schedule_3_line_11"] = excess_ss
    R["form_8863"] = study
    R["form_8880"] = saver
    R["schedule_3_line_1"] = foreign_credit
    R["form_8959"] = {"medicare_wages": rnd(medicare_wages), "threshold": am_thr,
                      "tax_on_wages": am_wages_tax, "tax_on_se_income": am_se_tax,
                      "total": add_medicare, "withheld_credit": rnd(add_medicare_withheld)}
    R["form_8960"] = {"royalties": rnd(royalty_income), "net_investment_income": rnd(nii), "magi": agi, "threshold": nr["threshold"][status],
                      "niit": niit}
    R["social_security_worksheet"] = ss_sheet
    R["form_8889"] = hsa
    R["ira_deduction"] = ira_rows
    R["eitc"] = eitc
    R["form_1099r"] = rdist["rows"]
    R["schedule_2"] = {"line_8_additional_tax_on_retirement_distributions": schedule_2_line_8,
                       "form_5329_required": rdist["form_5329_required"]}
    R["credits"] = {"qualifying_children": len(kids), "other_dependents": others,
                    "child_and_dependent_credit_before_phaseout": ctc_gross + odc_gross,
                    "phaseout_reduction": reduction, "nonrefundable_applied": line_19,
                    "additional_child_tax_credit": actc}
    R["summary"] = {
        "total_income": line_9, "agi": agi, "taxable_income": line_15, "total_tax": line_24a,
        "total_payments": line_33,
        "refund": line_34, "amount_owed": line_37,
        "marginal_ordinary_rate": marginal_rate(qd["ordinary_taxable_income"], rules["brackets"][status]),
        "effective_rate_on_agi": (line_24a / agi).quantize(D("0.0001")) if agi > 0 else ZERO,
    }

    # ---- limitations the user must know about ----------------------------------------------------------------------
    if use_itemized and marginal_rate(qd["ordinary_taxable_income"], rules["brackets"][status]) == D("0.37"):
        warnings.append("37%-bracket itemized-deduction limitation (OBBBA) is not modelled.")
    warnings.append("Not modelled: Form 6251 (AMT is only screened), Form 8615 (kiddie tax is only flagged), Form 1116, "
                    "the Form 2210 annualized method, K-1 collectibles and unrecaptured 1250 gain. "
                    "State returns are computed separately (calculate_state_return).")
    R["warnings"] = warnings
    return R


# ---------------------------------------------------------------------------
# JSON + presentation helpers
# ---------------------------------------------------------------------------
def to_jsonable(o: Any) -> Any:
    if isinstance(o, Decimal):
        return int(o) if o == o.to_integral_value() else float(o)
    if isinstance(o, dict):
        return {str(k): to_jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [to_jsonable(v) for v in o]
    if hasattr(o, "value") and isinstance(o, Owner | FilingStatus):
        return o.value
    return o


LINE_LABELS = [
    ("line_1a", "Wages (W-2 box 1)"), ("line_1e", "Taxable dependent care benefits (Form 2441)"), ("line_2a", "Tax-exempt interest"), ("line_2b", "Taxable interest"),
    ("line_3a", "Qualified dividends"), ("line_3b", "Ordinary dividends"), ("line_4b", "IRA distributions, taxable"),
    ("line_5b", "Pensions and annuities, taxable"),
    ("line_6a", "Social Security benefits"), ("line_6b", "Social Security taxable"), ("line_7", "Capital gain or (loss)"),
    ("line_8", "Additional income (Sched. 1: business, rental, K-1, other)"),
    ("line_9", "Total income"), ("line_10", "Adjustments (Sched. 1)"), ("line_11", "Adjusted gross income"),
    ("line_12e", "Standard or itemized deduction"), ("line_12f", "Charitable deduction for non-itemizers"),
    ("line_13a", "Additional deductions (Sched. 1-A)"), ("line_13b", "QBI deduction (Sec. 199A)"),
    ("line_14", "Total deductions"),
    ("line_15", "Taxable income"), ("line_16", "Tax"), ("line_19", "Child/dependent credits"), ("line_20", "Credits from Schedule 3"),
    ("line_22", "Tax after credits"), ("line_23", "Other taxes (SE, Addl Medicare, NIIT, early-distribution tax)"),
    ("line_24a", "TOTAL TAX"), ("line_25d", "Withholding"), ("line_26", "Estimated payments"),
    ("line_27", "Earned income credit"), ("line_28", "Additional child tax credit"), ("line_31", "Refundable credits and payments from Schedule 3"),
    ("line_32c", "Refundable credits (assumes Schedule 3-A line 32b is zero)"), ("line_33", "Total payments"),
    ("line_34", "REFUND"), ("line_37", "AMOUNT YOU OWE"), ("line_38", "Estimated tax penalty (included above)"),
]


def render_audit_markdown(result: Form1040Result) -> str:
    rows = ["| Form 1040 line | Description | Amount |", "|---|---|---:|"]
    for key, label in LINE_LABELS:
        v = result.get(key)
        if v is None:
            continue
        if v == 0 and key not in ("line_16", "line_24a", "line_34", "line_37", "line_11", "line_15"):
            continue
        rows.append(f"| {key.replace('line_', '')} | {label} | {_money(v)} |")
    s = result["summary"]
    out = [
        f"**Tax year {result['tax_year']} - filing status: {result['filing_status'].upper()} - "
        f"deduction: {result['deduction_method']}**", "", *rows, "",
        f"Marginal ordinary rate: {s['marginal_ordinary_rate'] * 100:.0f}% | "
        f"effective rate on AGI: {s['effective_rate_on_agi'] * 100:.1f}%",
    ]
    if result.get("warnings"):
        out += ["", "**Warnings**", *[f"- {w}" for w in result["warnings"]]]
    return "\n".join(out)


def _money(v: Decimal) -> str:
    v = _dec(v)
    return f"-${-v:,.0f}" if v < 0 else f"${v:,.0f}"


# ---------------------------------------------------------------------------
# Gap analysis
# ---------------------------------------------------------------------------
def _care_question(state: TaxReturnState) -> str | None:
    young = [d.name for d in state.profile.dependents if state.tax_year - d.birth_year <= 13]
    if state.dependent_care is None and (young or any(w.box10_dependent_care for w in state.w2s)):
        return ("[Credits] Did you pay for child or dependent care so you could work? Give the amount for each "
                "person, or say none.")
    return None


def _credit_questions(state: TaxReturnState, result: dict | None) -> list[str]:
    out = []
    if state.education is None:
        out.append("[Credits] Did you pay college or job-training tuition for yourself, your spouse or a dependent "
                   "(Form 1098-T)?")
    saved = any(sum(credits.contributions(state, o)) for o in (Owner.TAXPAYER, Owner.SPOUSE))
    if state.retirement_savings is None and saved and result is not None and result["line_11"] <= 80500:
        out.append("[Credits] For the saver's credit: were you or your spouse a full-time student, did you put money "
                   "in a Roth IRA, and what retirement distributions have you taken since 2024?")
    return out


def get_missing_or_clarifying_questions(state: TaxReturnState, result: Form1040Result | None = None) -> list[str]:
    """Targeted questions, most important first. Pure function of the current state."""
    q: list[str] = []
    p = state.profile
    if p.filing_status is None:
        q.append("[Profile] What is your filing status for 2026 (single, married filing jointly, married filing "
                 "separately, head of household, qualifying surviving spouse)?")
    if p.taxpayer_birth_year is None:
        q.append("[Profile] What year were you born? (Affects the standard deduction and the senior deduction.)")
    if p.filing_status in (FilingStatus.MFJ, FilingStatus.MFS) and p.spouse_birth_year is None:
        q.append("[Profile] What year was your spouse born?")
    if not p.dependents_confirmed and not p.dependents:
        q.append("[Profile] Do you have any dependents (children or others you support)? Names, birth years, "
                 "and whether each has an SSN valid for employment.")
    if p.filing_status == FilingStatus.HOH and not p.dependents:
        q.append("[Profile] Head of household normally requires a qualifying person. Who qualifies?")

    has_income_docs = any([state.w2s, state.forms_1099, state.schedule_c, state.schedule_e, state.k1_1120s,
                             state.k1_1065, state.k1_1041, state.schedule_f])
    if not has_income_docs:
        q.append("[Income] No income documents are recorded yet. Do you have W-2s, 1099s, or K-1s? (Put the PDFs in your tax_docs folder rather than attaching them to the chat.)")

    for w in state.w2s:
        if w.box1_wages > 0 and w.box3_ss_wages == 0 and w.box5_medicare_wages == 0 and not w.box13_statutory_employee:
            q.append(f"[W-2 '{w.employer_name}'] Boxes 3-6 are empty. Please re-check Social Security and "
                     "Medicare wages/tax; they drive the Additional Medicare Tax and SE-tax coordination.")
        if w.box13_retirement_plan and state.adjustments.ira_deduction > 0:
            q.append(f"[W-2 '{w.employer_name}'] Box 13 shows a workplace retirement plan; the IRA deduction "
                     "may be limited. Please confirm the deductible amount.")

    for n in [f for f in state.forms_1099 if isinstance(f, Form1099NEC)]:
        if not state.schedule_c:
            q.append(f"[1099-NEC '{n.payer}'] What business is this income from, and what were the related "
                     "expenses (Schedule C)?")
            break
    for b in state.schedule_c:
        e = b.expenses
        total_exp = sum((getattr(e, f) for f in type(e).model_fields), ZERO)
        if total_exp == 0 and b.vehicle.total_miles == 0:
            q.append(f"[Schedule C '{b.name}'] No expenses entered. Any advertising, supplies, software, "
                     "insurance, contractors, travel, or other costs?")
        if b.vehicle.needs_split:
            q.append(mileage_split_message(b))
        elif b.vehicle.total_miles == 0 and e.car_and_truck_actual == 0:
            q.append(f"[Schedule C '{b.name}'] Did you drive a vehicle for the business? Business miles for January-June "
                     "and for July-December separately (the IRS rate changed on July 1), or actual expenses plus "
                     "total/commuting/business mileage?")
        if b.home_office.method == "none":
            q.append(f"[Schedule C '{b.name}'] Do you use part of your home regularly and exclusively for the "
                     "business (home office deduction)?")
    if (state.schedule_c or state.k1_1120s) and not state.adjustments.self_employed_health_insurance:
        q.append("[Adjustments] Did you pay health insurance premiums yourself (self-employed or S-corp "
                 "2% shareholder)? Total for 2026?")
    if state.schedule_c and not (state.adjustments.sep_ira_contribution or state.adjustments.solo_401k_employee_deferral
                                 or state.adjustments.solo_401k_employer_contribution):
        q.append("[Adjustments] Any SEP-IRA or Solo 401(k) contributions for 2026?")

    for k in state.k1_1120s:
        name = k.label
        if k.stock_basis_start_of_year is None and (k.box16d_distributions > 0 or k.box1_ordinary_business_income < 0):
            q.append(f"[K-1 '{name}'] What is your stock basis at the start of 2026? Needed to limit losses and "
                     "test distributions.")
        nick = k.entity_nickname.strip().lower()
        owns_w2 = any(w.is_s_corp_owner_wage or (nick and nick in w.employer_name.lower()) for w in state.w2s)
        if k.box1_ordinary_business_income > 0 and not owns_w2:
            q.append(f"[K-1 '{name}'] Do you receive a W-2 from this S corp? The IRS expects reasonable "
                     "compensation for owner-employees who work in the business.")
        if k.w2_wages == 0 and k.ubia == 0 and k.box1_ordinary_business_income > 0:
            q.append(f"[K-1 '{name}'] Box 17 W-2 wages / UBIA are zero. At higher incomes these limit the QBI "
                     "deduction; please check the K-1 statement.")
        if not k.is_sstb:
            q.append(f"[K-1 '{name}'] Is the business a specified service trade or business (health, law, "
                     "consulting, financial services, etc.)? Matters for QBI above the income threshold.")

    for k in state.k1_1065:
        tag = f"[K-1 '{k.label}']"
        losses = min(k.box1_ordinary_business_income, k.box2_net_rental_real_estate, k.box3_other_net_rental,
                     k.box8_net_short_term_gain, k.box9a_net_long_term_gain) < 0
        if k.basis_start_of_year is None and (k.box19a_distributions > 0 or losses):
            q.append(f"{tag} What was your basis in the partnership at the start of 2026, including your share of its debts? "
                     "It limits losses and tests distributions. It is not the capital account in item L.")
        if not k.limited_partner and k.box14a_self_employment == 0 and (k.box1_ordinary_business_income or k.guaranteed):
            q.append(f"{tag} Box 14 code A (self-employment earnings) is zero. Is that what the K-1 shows? General partners and "
                     "LLC member-managers usually have an amount there.")
        if k.box1_ordinary_business_income > 0 and k.w2_wages == 0 and k.ubia == 0:
            q.append(f"{tag} W-2 wages and UBIA from box 20 code Z are zero. At higher incomes these limit the QBI deduction; "
                     "please check the K-1 statement.")
        if not k.is_sstb:
            q.append(f"{tag} Is the business a specified service trade or business (health, law, consulting, financial services, "
                     "etc.)? Matters for QBI above the income threshold.")

    modelled = set(load_rules(state.tax_year)["retirement_distributions"]["modelled_codes"])
    for f in [x for x in state.forms_1099 if isinstance(x, Form1099R)]:
        tag = f"[1099-R '{f.payer}']"
        codes = set(f.box7_codes)
        if not codes <= modelled and f.taxable_amount_user is None:
            q.append(f"{tag} Code {f.box7_codes} is not modelled by ArcaTax. What is the taxable amount (from a "
                     "preparer or the IRS instructions)? Calculation waits for this.")
        elif f.box2b_taxable_not_determined and f.taxable_amount_user is None and "G" not in codes:
            q.append(f"{tag} Box 2b says the taxable amount was not determined. What is the taxable amount? "
                     "ArcaTax does not compute it; calculation waits for this.")
        if codes <= modelled and ("1" in codes or "S" in codes) and f.early_exception_claimed.value == "unknown":
            q.append(f"{tag} This is an early distribution. Does any exception to the additional tax apply (for "
                     "example disability, certain medical expenses, or a first home from an IRA)? Answer yes or "
                     "no; calculation waits for this. Exceptions themselves are not modelled.")
        if f.box7_ira_sep_simple and "G" not in codes:
            if f.qcd_any.value == "unknown":
                q.append(f"{tag} Did any part of this IRA distribution go directly to a charity (a qualified "
                         "charitable distribution)?")
            if f.rolled_over_amount == 0:
                q.append(f"{tag} Did you roll any of this over into another IRA or plan within 60 days? If so, "
                         "how much?")

    nd = state.new_deductions
    if nd and nd.car_loan_interest and nd.vehicle_qualifies is None:
        q.append("[Deductions] For the car loan interest: was the loan taken after 2024 on a new vehicle for personal use, "
                 "with final assembly in the United States?")
    if result is not None and result["form_2210"]["estimate"] and not result["form_2210"]["prior_year_known"]:
        q.append("[Payments] What were your 2025 total tax and AGI? They decide whether an estimated tax penalty applies.")

    ssas = [f for f in state.forms_1099 if isinstance(f, FormSSA1099)]
    if any(f.includes_prior_year_lump_sum.value == "unknown" for f in ssas):
        q.append("[SSA-1099] Does box 3 include benefits for an earlier year (a footnote on the form says so)? "
                 "Answer yes or no.")
    if ssas and p.filing_status == FilingStatus.MFS and not p.lived_apart_from_spouse_all_year:
        q.append("[SSA-1099] Did you live apart from your spouse for all of 2026? ArcaTax assumes you did not, which "
                 "makes more of your benefits taxable.")

    if any(isinstance(f, Form1099B) for f in state.forms_1099):
        if (not state.carryovers.short_term and not state.carryovers.long_term
                and state.checklist.last_year.capital_loss_carryover is not False):   # user already said no
            q.append("[Capital gains] Did you have a capital loss carryover from your 2025 return?")

    if state.itemized is None:
        q.append("[Deductions] Do you pay mortgage interest, state/local income or property taxes, or make "
                 "charitable gifts? Itemizing is compared automatically if you share amounts.")
    if ((state.schedule_c or state.k1_1120s or state.k1_1065 or state.forms_1099)
            and state.payments.estimated_tax_payments == 0
            and state.checklist.last_year.estimated_or_applied is not False):           # user already said no
        q.append("[Payments] Did you make any 2026 estimated tax payments (Form 1040-ES), or apply a 2025 "
                 "overpayment?")
    if has_income_docs:
        social = "" if ssas or state.other_income.social_security_taxable else "Social Security (SSA-1099), "
        q.append(f"[Other income] Any {social}retirement distributions (1099-R), unemployment "
                 "(1099-G), or other income not yet entered?")
        if state.new_deductions is None:
            q.append("[Deductions] Did you earn tips or overtime, or pay interest on a loan for a new US-assembled "
                     "vehicle? Also any student loan interest (1098-E) or HSA contributions?")
        if state.marketplace is None:
            q.append("[Credits] Did you or a family member have Marketplace health coverage (Form 1095-A)?")
    if (care := _care_question(state)):
        q.append(care)
    q.extend(_credit_questions(state, result))
    if any(isinstance(f, Form1099B) and f.reported_to_you and f.basis_reported is None for f in state.forms_1099):
        q.append("[Sales] On each Form 1099-B, was the cost basis reported to the IRS (box 12)?")
    if result is not None and p.eitc_requirements_met is None and result["eitc"]["possible_credit"]:
        q.append("[Credits] For the earned income credit: do you (and your spouse) have Social Security numbers "
                 "valid for work, were you U.S. citizens or resident aliens who lived in the U.S. more than half "
                 "the year, with no Form 2555, no one able to claim you as their qualifying child, and no IRS ban "
                 "on the credit?")
    return [x for x in q if x]
