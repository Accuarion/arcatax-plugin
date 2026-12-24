"""A line-by-line guide for entering the computed return into the IRS's Free File Fillable Forms (or any tax
software), plus 'check figures' to compare against the totals that software calculates.

ArcaTax does NOT file returns. This guide is a cross-check and a typing aid, nothing more. Output contains amounts,
the user's own nicknames and descriptions, and fixed form/line names; never identity details.

Form names and the list of supported forms come from the IRS page "Free File Fillable Forms: Program limitations
and available forms" as published for tax year 2025 (the 2026 filing season). Line numbers are those of the 2025
forms; the IRS renumbers some lines each year, so always trust the labels on screen.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from . import asset_books
from .engine import standard_mileage
from .schema import (
    Form1099B,
    Form1099DIV,
    Form1099INT,
    Form1099NEC,
    Form1099R,
    FormSSA1099,
    Owner,
    ScheduleCExpenses,
    TaxReturnState,
)

D = Decimal

SCHEDULE_C_LINES = {
    "advertising": "Line 8 Advertising", "car_and_truck_actual": "Line 9 Car and truck expenses",
    "commissions_and_fees": "Line 10 Commissions and fees", "contract_labor": "Line 11 Contract labor",
    "depletion": "Line 12 Depletion", "depreciation_and_179": "Line 13 Depreciation (from Form 4562)",
    "employee_benefit_programs": "Line 14 Employee benefit programs",
    "insurance_other_than_health": "Line 15 Insurance (other than health)", "interest_mortgage": "Line 16a Mortgage interest",
    "interest_other": "Line 16b Other interest", "legal_and_professional": "Line 17 Legal and professional services",
    "office_expense": "Line 18 Office expense", "pension_profit_sharing_employees": "Line 19 Pension and profit-sharing plans",
    "rent_vehicles_equipment": "Line 20a Rent: vehicles, machinery, equipment", "rent_other_property": "Line 20b Rent: other business property",
    "repairs_and_maintenance": "Line 21 Repairs and maintenance", "supplies": "Line 22 Supplies",
    "taxes_and_licenses": "Line 23 Taxes and licenses", "travel": "Line 24a Travel", "utilities": "Line 25 Utilities",
    "wages": "Line 26 Wages", "other": "Line 27a Other expenses",
}
SCHEDULE_E_LINES = {
    "advertising": "Line 5 Advertising", "auto_and_travel": "Line 6 Auto and travel", "cleaning_and_maintenance": "Line 7 Cleaning and maintenance",
    "commissions": "Line 8 Commissions", "insurance": "Line 9 Insurance", "legal_and_professional": "Line 10 Legal and other professional fees",
    "management_fees": "Line 11 Management fees", "mortgage_interest": "Line 12 Mortgage interest paid to banks",
    "other_interest": "Line 13 Other interest", "repairs": "Line 14 Repairs", "supplies": "Line 15 Supplies",
    "taxes": "Line 16 Taxes", "utilities": "Line 17 Utilities", "depreciation": "Line 18 Depreciation (Form 4562)", "other": "Line 19 Other",
}


def _n(x: Any) -> float | int:
    d = x if isinstance(x, Decimal) else D(str(x))
    return int(d) if d == d.to_integral_value() else float(d)


def _e(where: str, amount: Any, note: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {"where": where, "enter": _n(amount)}
    if note:
        out["note"] = note
    return out


def build_guide(state: TaxReturnState, result: dict[str, Any], rules: dict[str, Any]) -> dict[str, Any]:
    state = asset_books.apply(state)[0]
    sections: list[dict[str, Any]] = []

    def add(form: str, when: str, entries: list[dict[str, Any]], note: str = "") -> None:
        sections.append({"step": len(sections) + 1, "form": form, "why_needed": when, "entries": entries,
                         **({"note": note} if note else {})})

    prof = state.profile
    kids = result["credits"]["qualifying_children"] + result["credits"]["other_dependents"]
    add("Form 1040 (U.S. Individual Income Tax Return)",
        "Always. Start here; most lines fill in automatically from the other forms you add.",
        [{"where": "Filing status", "enter": result["filing_status"].upper()},
         {"where": "Your name, SSN, address, dependents' names and SSNs, bank details for refund",
          "enter": "YOU type these; ArcaTax never has them"},
         {"where": "Dependents", "enter": f"{kids} listed in ArcaTax (names and SSNs: you type)"}],
        "Free File Fillable Forms supports calendar-year Form 1040 (not 1040-SR).")

    for i, w in enumerate(state.w2s, 1):
        e = [_e("Box 1 Wages, tips, other compensation", w.box1_wages), _e("Box 2 Federal income tax withheld", w.box2_federal_withheld),
             _e("Box 3 Social security wages", w.box3_ss_wages), _e("Box 4 Social security tax withheld", w.box4_ss_withheld),
             _e("Box 5 Medicare wages and tips", w.box5_medicare_wages), _e("Box 6 Medicare tax withheld", w.box6_medicare_withheld)]
        if w.box7_ss_tips:
            e.append(_e("Box 7 Social security tips", w.box7_ss_tips))
        e.append({"where": "Employer name, EIN, address; your name and SSN; boxes 12-20", "enter": "YOU type these from your W-2"})
        add(f"Form W-2 (Wage and Tax Statement) #{i} - \"{w.employer_name}\" ({w.owner.value})",
            "One per W-2. Flows to Form 1040 lines 1a and 25a.", e)

    ints = [f for f in state.forms_1099 if isinstance(f, Form1099INT)]
    divs = [f for f in state.forms_1099 if isinstance(f, Form1099DIV)]
    k1_int = sum((k.box4_interest for k in state.k1_1120s), D(0))
    k1_div = sum((k.box5a_ordinary_dividends for k in state.k1_1120s), D(0))
    p_int = sum((k.box5_interest for k in state.k1_1065), D(0))
    t_int = sum((k.box1_interest for k in state.k1_1041), D(0))
    t_div = sum((k.box2a_ordinary_dividends for k in state.k1_1041), D(0))
    p_div = sum((k.box6a_ordinary_dividends for k in state.k1_1065), D(0))
    if ints or divs or k1_int or k1_div or p_int or p_div:
        e = [_e(f"Part I interest - \"{f.payer}\"", f.box1_interest + f.box3_us_obligations_interest) for f in ints]
        e += [_e(f"Part II ordinary dividends - \"{f.payer}\"", f.box1a_ordinary_dividends) for f in divs]
        e += [_e("Part I/II - S-corporation K-1 interest", k1_int)] if k1_int else []
        e += [_e("Part II - S-corporation K-1 ordinary dividends", k1_div)] if k1_div else []
        e += [_e("Part I - partnership K-1 interest", p_int)] if p_int else []
        e += [_e("Part II - partnership K-1 ordinary dividends", p_div)] if p_div else []
        e += [_e("Part I - estate or trust K-1 interest", t_int)] if t_int else []
        e += [_e("Part II - estate or trust K-1 ordinary dividends", t_div)] if t_div else []
        add("Schedule B (Interest and Ordinary Dividends)", "You have interest and/or dividends. Payer names: you type.", e,
            f"Totals should be interest {_n(result['line_2b'])} (Form 1040 line 2b) and dividends {_n(result['line_3b'])} (line 3b). "
            f"Qualified dividends {_n(result['line_3a'])} go on Form 1040 line 3a; tax-exempt interest {_n(result['line_2a'])} on line 2a.")

    if result["schedule_e"]["trusts"] or result["schedule_1_adjustments"]["trust_excess_deductions"]:
        e = []
        for x in result["schedule_e"]["trusts"]:
            name = state.k1_1041[x["index"]].label
            e += [_e(f"Part III - \"{name}\": line 33 column (d) passive income", x["passive"])] if x["passive"] else []
            e += [_e(f"Part III - \"{name}\": line 33 column (f) other income", x["other"])] if x["other"] else []
        if result["schedule_1_adjustments"]["trust_excess_deductions"]:
            e.append(_e("Schedule 1 line 24k Excess deductions from Schedule K-1 (Form 1041)",
                        result["schedule_1_adjustments"]["trust_excess_deductions"]))
        add("Estate and trust K-1 amounts", "You got a Schedule K-1 (Form 1041).", e,
            "Interest, dividends and capital gains from the K-1 are already in Schedules B and D.")

    for x in result["form_2555"]:
        add(f"Form 2555 ({x['owner']})", "You are excluding pay earned abroad. Fill the form by hand.",
            [_e("Qualifying days in the year", x["days"]), _e("Line 37 Maximum exclusion", 132900),
             _e("Foreign earned income", x["earned"]), _e("Housing exclusion", x["housing_exclusion"]),
             _e("Foreign earned income exclusion", x["income_exclusion"]),
             _e("Total, also Schedule 1 line 8d", x["total"])])
    if result.get("form_1116"):
        e = []
        for row in result["form_1116"]["categories"]:
            name = row["category"]
            e += [_e(f"{name} category - gross foreign income", row["gross_income"]),
                  _e(f"{name} category - taxable foreign income", row["taxable_income"]),
                  _e(f"{name} category - foreign tax paid", row["tax_paid"]),
                  _e(f"{name} category - limitation", row["limit"])]
        e.append(_e("Total credit, Schedule 3 line 1", result["form_1116"]["credit"]))
        add("Form 1116 (Foreign Tax Credit)", "You claim the credit with its limit. Fill one form per category by hand.", e)

    h = result.get("schedule_h")
    if h:
        add("Schedule H (Household Employment Taxes)", "You had a household employee. Fill the form by hand.",
            [_e("Social security and Medicare wages", h["wages"]), _e("Social security and Medicare tax", h["fica"]),
             _e("Federal income tax withheld", h["withheld"]), _e("FUTA tax", h["futa"]),
             _e("Total, also Schedule 2 line 17a", h["total"])])
    for x in result.get("uncollected_wages") or []:
        number = "4137" if x["kind"] == "unreported_tips" else "8919"
        add(f"Form {number} ({x['owner']})", "Pay with no Social Security or Medicare tax taken out. Fill by hand.",
            [_e("Wages", x["wages"]), _e("Tax, also Schedule 2 line 16", x["tax"])])
    for x in result.get("form_8606") or []:
        add(f"Form 8606 ({x['owner']})", "You have after-tax money in an IRA. Fill the form by hand.",
            [_e("Total basis", x["basis"]), _e("Year-end value of all IRAs", x["year_end_value"]),
             _e("Distributions", x["distributions"]), _e("Converted to Roth", x["conversions"]),
             _e("Nontaxable part", x["nontaxable"]), _e("Basis carried to next year", x["basis_carried_forward"])])
    debt = result.get("form_982")
    if debt and debt["excluded"]:
        add("Form 982 (Reduction of Tax Attributes)", "You excluded canceled debt. Fill the form by hand.",
            [_e("Line 2 Total excluded", debt["excluded"])])
    credit = result.get("other_credits") or {}
    for key, title, where in (("adoption", "Form 8839 (Adoption)", "Schedule 3 line 6c"),
                              ("adoption_refundable", "Form 8839 (Adoption, refundable part)", "Form 1040 line 30"),
                              ("elderly", "Schedule R (Elderly)", "Schedule 3 line 6d"),
                              ("charger", "Form 8911 (EV charger)", "Schedule 3 line 6j")):
        if credit.get(key):
            add(title, "You qualify for this credit. Fill the form by hand.", [_e(where, credit[key])])

    sales = [f for f in state.forms_1099 if isinstance(f, Form1099B)]
    sd = result["schedule_d"]
    k1_gain = any(k.box7_net_short_term_gain or k.box8a_net_long_term_gain for k in state.k1_1120s)
    limited = result["partnerships"]                 # amounts after the basis limit
    k1_gain = k1_gain or any(p["short_term"] or p["long_term"] or p["gain_over_basis"] for p in limited)
    k1_gain = k1_gain or any(t.box3_short_term_gain or t.box4a_long_term_gain or t.box11c_short_term_loss_carryover
                             or t.box11d_long_term_loss_carryover for t in state.k1_1041)
    cap_dist = sum((d.box2a_capital_gain_distributions for d in divs), D(0))
    home = result.get("home_sale")
    home = home if home and home["reported"] else None
    if sales or home or k1_gain or cap_dist or state.carryovers.short_term or state.carryovers.long_term:
        e: list[dict[str, Any]] = []
        for s in sales:
            adj = f"; adjustment code W (wash sale) {_n(s.wash_sale_loss_disallowed)}" if s.wash_sale_loss_disallowed else ""
            e.append({"where": f"Form 8949 ({s.term}-term) - \"{s.description}\"",
                      "enter": f"proceeds {_n(s.proceeds)}, cost basis {_n(s.cost_basis)}{adj}; dates: "
                               f"{'VARIOUS' if s.acquired_various else (s.date_acquired or 'your 1099-B')} acquired, "
                               f"{s.date_sold or 'your 1099-B'} sold"})
        if home:
            h = state.home_sale
            x = f"proceeds {_n(h.sales_price)}, cost plus selling expenses {_n(h.cost_and_improvements - h.depreciation_after_may_1997 + h.selling_expenses)}"
            if home["excluded"]:
                x += f"; adjustment code H {_n(-home['excluded'])} (excluded gain)"
            e.append({"where": f"Form 8949 ({home['term']}-term, box C or F) - \"Main home\"", "enter": x})
        if cap_dist:
            e.append(_e("Schedule D line 13 Capital gain distributions", cap_dist))
        if sd["line_18_rate_28_gain"]:
            e.append(_e("Schedule D line 18 28% rate gain", sd["line_18_rate_28_gain"],
                        "tax then comes from the Schedule D Tax Worksheet"))
        if sd["line_19_unrecaptured_1250_gain"]:
            e.append(_e("Schedule D line 19 Unrecaptured section 1250 gain", sd["line_19_unrecaptured_1250_gain"],
                        "tax then comes from the Schedule D Tax Worksheet"))
        for k in state.k1_1120s:
            if k.box7_net_short_term_gain:
                e.append(_e("Schedule D line 5 K-1 net short-term gain", k.box7_net_short_term_gain))
            if k.box8a_net_long_term_gain:
                e.append(_e("Schedule D line 12 K-1 net long-term gain", k.box8a_net_long_term_gain))
        for t in state.k1_1041:
            short = t.box3_short_term_gain - t.box11c_short_term_loss_carryover
            long = t.box4a_long_term_gain - t.box11d_long_term_loss_carryover
            e += [_e("Schedule D line 5 estate or trust K-1", short)] if short else []
            e += [_e("Schedule D line 12 estate or trust K-1", long)] if long else []
        for p in limited:
            if p["short_term"]:
                e.append(_e("Schedule D line 5 partnership K-1 net short-term gain", p["short_term"]))
            if p["long_term"]:
                e.append(_e("Schedule D line 12 partnership K-1 net long-term gain", p["long_term"]))
            if p["gain_over_basis"]:
                e.append(_e(f"Form 8949 (long-term) - distributions above your basis in \"{p['label']}\"", p["gain_over_basis"]))
        if state.carryovers.short_term:
            e.append(_e("Schedule D line 6 Short-term capital loss carryover", state.carryovers.short_term))
        if state.carryovers.long_term:
            e.append(_e("Schedule D line 14 Long-term capital loss carryover", state.carryovers.long_term))
        add("Form 8949 and Schedule D (Capital Gains and Losses)", "You sold investments or have capital gains/losses.", e,
            "On Form 8949 choose the box (A/B/C short-term, D/E/F long-term) that matches your 1099-B: whether basis was "
            "reported to the IRS. ArcaTax does not track that. Negative amounts need a minus sign in this IRS tool.")

    r1, r2 = (rules["business"][f"standard_mileage_rate_{h}"] for h in ("h1", "h2"))
    for farm in state.schedule_f:
        row = next(x for x in result["schedule_f"] if x["id"] == farm.id)
        add(f"Schedule F - {farm.name}", "You ran a farm.",
            [_e("Line 9 Gross income", row["gross_income"]), _e("Line 33 Total expenses", row["expenses"]),
             _e("Line 34 Net farm profit or loss (also Schedule 1 line 6)", row["net_profit"])])
    for b in state.schedule_c:
        row = next((r for r in result["schedule_c"] if r["id"] == b.id), None)
        nec = sum((f.box1_nonemployee_compensation for f in state.forms_1099
                   if isinstance(f, Form1099NEC) and (f.business_id == b.id or (f.business_id is None and b is state.schedule_c[0]))), D(0))
        e = [_e("Line 1 Gross receipts or sales (include 1099-NEC income)", b.gross_receipts + nec)]
        if b.returns_and_allowances:
            e.append(_e("Line 2 Returns and allowances", b.returns_and_allowances))
        if b.cost_of_goods_sold:
            e.append(_e("Line 4 Cost of goods sold (Part III)", b.cost_of_goods_sold))
        if b.other_income:
            e.append(_e("Line 6 Other income", b.other_income))
        for fname, label in SCHEDULE_C_LINES.items():
            v = getattr(b.expenses, fname)
            if v:
                e.append(_e(label, v))
        if b.expenses.meals:
            e.append(_e("Line 24b Meals (50% deductible amount)", b.expenses.meals * rules["business"]["meals_deductible_pct"]))
        if b.vehicle.use_standard_mileage and b.vehicle.total_miles:
            e.append(_e("Line 9 Car and truck expenses - standard mileage", standard_mileage(b, rules),
                        f"{_n(b.vehicle.business_miles_h1)} miles January-June x ${r1}/mile + {_n(b.vehicle.business_miles_h2)} "
                        f"miles July-December x ${r2}/mile"
                        + (f" + ${_n(b.vehicle.parking_and_tolls)} parking and tolls" if b.vehicle.parking_and_tolls else "")
                        + "; Part IV vehicle information required"))
        if b.home_office.method != "none" and row:
            e.append(_e("Line 30 Business use of home" if b.home_office.method == "simplified" else "Form 8829 result -> line 30",
                        row["home_office"], "simplified method worksheet" if b.home_office.method == "simplified" else "Form 8829"))
        add(f"Schedule C (Profit or Loss From Business) - \"{b.name}\" ({b.owner.value})", "Self-employment business.", e,
            "Depreciation needs Form 4562 (add it from within Schedule C); home office actual-expense method needs Form 8829."
            + (f" Engine net profit for this business: {_n(row['net_profit'])}." if row else ""))

    se = result["schedule_se"]
    if se["by_person"]:
        add("Schedule SE (Self-Employment Tax)", "Net self-employment profit of $400 or more.",
            [_e(f"{p} net profit" + (" from Schedule C" if not d.get("from_partnerships") else
                                     f" (of which partnerships, box 14 code A: {_n(d['from_partnerships'])})"),
                d["net_profit"], f"self-employment tax {_n(d['se_tax'])}")
             for p, d in se["by_person"].items()],
            "Schedule SE fills from Schedule C in the IRS tool; the totals below are for checking."
            + (" Partnership earnings do not fill by themselves: type them on line 2." if state.k1_1065 else ""))

    if state.schedule_e or state.k1_1120s or state.k1_1065:
        e = []
        for r in state.schedule_e:
            if r.royalties_received:
                e.append(_e(f"Part I - \"{r.property_description}\": Line 4 Royalties received (type 6)", r.royalties_received))
            else:
                e.append(_e(f"Part I - \"{r.property_description}\": Line 3 Rents received", r.rents_received))
            for fname, label in SCHEDULE_E_LINES.items():
                v = getattr(r.expenses, fname)
                if v:
                    e.append(_e(f"Part I - \"{r.property_description}\": {label}", v))
        for k in state.k1_1120s:
            kind = "nonpassive" if k.material_participation else "passive"
            e.append(_e(f"Part II (S corporation) - \"{k.label}\": ordinary income, {kind} column",
                        k.box1_ordinary_business_income, "corporation name and EIN: you type from the K-1"))
            if k.box2_net_rental_real_estate or k.box3_other_net_rental:
                e.append(_e(f"Part II - \"{k.label}\": net rental income (passive)",
                            k.box2_net_rental_real_estate + k.box3_other_net_rental))
        for p in limited:
            e.append(_e(f"Part II (partnership) - \"{p['label']}\": ordinary income, "
                        f"{'nonpassive' if p['material_participation'] else 'passive'} column", p["ordinary"],
                        "partnership name and EIN: you type from the K-1"))
            if p["guaranteed_payments"]:
                e.append(_e(f"Part II - \"{p['label']}\": guaranteed payments (nonpassive, on their own line)",
                            p["guaranteed_payments"]))
            if p["rental"]:
                e.append(_e(f"Part II - \"{p['label']}\": net rental income (passive)", p["rental"]))
        note = ("Keep your S-corporation stock/debt basis records; Form 7203 is not in the IRS tool's list. "
                if state.k1_1120s else "")
        if state.k1_1065:
            note += "Keep a yearly record of your basis in each partnership. "
        if result["schedule_e"]["passive_suspended"]:
            note += "Passive losses are limited: add Form 8582. "
        add("Schedule E (Supplemental Income and Loss)", "Rental property and/or K-1 income.", e, note.strip())

    q = result.get("form_8995")
    if q:
        thr = rules["qbi"]["threshold"][result["filing_status"]]
        over = q["taxable_income_before_qbi"] > thr
        add("Form 8995-A (Qualified Business Income Deduction)" if over else "Form 8995 (Qualified Business Income Deduction Simplified Computation)",
            "Taxable income before the QBI deduction is " + ("above" if over else "at or below") + f" the {_n(thr)} threshold.",
            [_e(f"QBI - \"{x['business']}\"", x["qbi"], f"wage/UBIA limit {_n(x['wage_ubia_limit'])}") for x in q["businesses"]]
            + [_e("Qualified REIT dividends / PTP (Section 199A dividends)", q["reit_ptp_component"] / rules["qbi"]["reit_ptp_rate"])]
            if q["reit_ptp_component"] else [_e(f"QBI - \"{x['business']}\"", x["qbi"], f"wage/UBIA limit {_n(x['wage_ubia_limit'])}") for x in q["businesses"]],
            "W-2 wages and UBIA per business come from your K-1 statement / records. SSTB status matters above the threshold.")

    if result.get("schedule_a") and result["deduction_method"] == "itemized":
        a = result["schedule_a"]
        add("Schedule A (Itemized Deductions)", "Itemizing beats the standard deduction.",
            [_e("Medical and dental (after the 7.5% AGI floor)", a["medical_after_floor"]),
             _e("State and local taxes (after the SALT cap)", a["salt_deductible"], f"paid {_n(a['salt_paid'])}, cap {_n(a['salt_cap'])}"),
             _e("Home mortgage interest", a["mortgage_interest"]), _e("Investment interest (Form 4952 if needed)", a["investment_interest"]),
             _e("Gifts to charity (after the 0.5% AGI floor)", a["charity_after_floor"]),
             _e("Casualty (disaster) and other", a["casualty_and_other"])],
            "Enter the amounts you paid in the IRS tool's fields; it applies the floors and caps itself. These are the "
            "deductible amounts to expect.")

    adj = result["schedule_1_adjustments"]
    e = []
    for key, label in (("taxable_state_refund", "Line 1 Taxable state or local refund"),
                       ("unemployment", "Line 7 Unemployment compensation"), ("gambling_winnings", "Line 8b Gambling")):
        if result["schedule_1_income"][key]:
            e.append(_e(label, result["schedule_1_income"][key]))
    if adj["student_loan"]:
        e.append(_e("Line 21 Student loan interest deduction", adj["student_loan"]))
    if result["line_8"]:
        e.append(_e("Part I: business income (Sch. C) / rental, K-1 (Sch. E) / other income", result["line_8"], "flows from the schedules"))
    if result.get("form_4797"):
        e.append(_e("Line 4 Other gains or losses (Form 4797)", result["form_4797"]["ordinary"], "included in Part I"))
    for lab, v in (("Part II: deductible part of self-employment tax", adj["se_tax_deduction"]),
                   ("Part II: SEP / SIMPLE / qualified plans", adj["sep_solo_401k"]),
                   ("Part II: self-employed health insurance", adj["self_employed_health_insurance"]),
                   ("Part II: HSA (Form 8889), IRA, other adjustments", adj["hsa_ira_other"])):
        if v:
            e.append(_e(lab, v))
    if e:
        add("Schedule 1 (Additional Income and Adjustments to Income)", "You have business/rental/other income or adjustments.", e)
    if result["line_13a"]:
        a = result["schedule_1a"]
        rows = [_e(label, a[key]) for key, label in (("tips", "Line 15 Qualified tips deduction"),
                                                     ("overtime", "Line 27 Qualified overtime deduction"),
                                                     ("car_loan", "Line 36 Car loan interest deduction"),
                                                     ("senior", "Line 43 Enhanced deduction for seniors")) if a[key]]
        add("Schedule 1-A (Additional Deductions)", "Tips, overtime, car loan interest or the senior deduction.",
            [_e("Line 44 Total additional deductions (goes to Form 1040 line 13a)", result["line_13a"])] + rows,
            "Follow the form's own eligibility questions; amounts here are what ArcaTax computed.")

    cr = result["credits"]
    if cr["qualifying_children"] or cr["other_dependents"]:
        add("Schedule 8812 (Credits for Qualifying Children and Other Dependents)", "You listed dependents.",
            [_e("Qualifying children (under 17, valid SSN)", cr["qualifying_children"]), _e("Other dependents", cr["other_dependents"]),
             _e("Credit before income phase-out", cr["child_and_dependent_credit_before_phaseout"]),
             _e("Refundable portion (Additional Child Tax Credit)", cr["additional_child_tax_credit"])])

    if result["line_20"] or result["line_31"]:
        e = []
        if result["schedule_3_line_1"]:
            e.append(_e("Line 1 Foreign tax credit", result["schedule_3_line_1"],
                        "Form 1116 not attached; line 8 carries it to Form 1040 line 20"))
        if result["form_2441"]["credit"]:
            e.append(_e("Line 2 Child and dependent care credit", result["form_2441"]["credit"],
                        "From Form 2441 line 11; line 8 carries it to Form 1040 line 20"))
        for key, where, label in (("form_8863", "nonrefundable", "Line 3 Education credits (Form 8863 line 19)"),
                                  ("form_8880", "credit", "Line 4 Saver's credit (Form 8880 line 12)")):
            if result[key][where]:
                e.append(_e(label, result[key][where], "Line 8 carries it to Form 1040 line 20"))
        if result["form_8962"]["net"]:
            e.append(_e("Line 9 Net premium tax credit (Form 8962 line 26)", result["form_8962"]["net"],
                        "line 15 carries it to Form 1040 line 31"))
        if result["schedule_3_line_11"]:
            e.append(_e("Line 11 Excess Social Security tax withheld", result["schedule_3_line_11"],
                        "line 15 carries it to Form 1040 line 31"))
        add("Schedule 3 (Additional Credits and Payments)",
            "Foreign tax on your 1099s, care expenses, or more Social Security tax withheld than the yearly maximum.", e)

    if result["line_29"]:
        add("Form 8863 (Education Credits)", "Refundable part of the American opportunity credit.",
            [_e("Line 8, goes to Form 1040 line 29", result["line_29"])])

    ptc = result["form_8962"]["lines"]
    if ptc:
        add("Form 8962 (Premium Tax Credit)", "You had Marketplace health coverage (Form 1095-A).",
            [_e(f"Line {k}", v) for k, v in ptc.items() if k in ("3", "8a", "24", "25", "26", "27") and v],
            "Excess advance payments go to Schedule 2 line 1a and are repaid in full.")

    care = result["form_2441"]["lines"]
    if care:
        add("Form 2441 (Child and Dependent Care Expenses)", "You paid for care, or your W-2 shows box 10 benefits.",
            [_e(f"Line {k}", v) for k, v in care.items() if k in ("3", "11", "25", "26") and v],
            "Part I needs each care provider's name, address and identifying number.")

    ei = result["eitc"]
    if result["line_27"] and ei["children"]:
        add("Schedule EIC (Earned Income Credit)", "You claim the earned income credit with a qualifying child.",
            [_e("Qualifying children listed", ei["children"], ", ".join(ei["child_names"])),
             _e("Credit (goes to Form 1040 line 27a)", result["line_27"])])

    if result["line_27"] or result["line_28"]:
        add("Schedule 3-A (Federal Public Benefit)", "You claim a refundable credit.",
            [_e("Form 1040 line 32a, which Schedule 3-A starts from", result["line_32a"])],
            "ArcaTax does not complete this schedule and assumes its result for Form 1040 line 32b is zero. If it is not "
            "zero, your total payments and refund are lower than the check figures below.")

    f59, f60 = result["form_8959"], result["form_8960"]
    if f59["total"] or f59["withheld_credit"]:
        add("Form 8959 (Additional Medicare Tax)", "Medicare wages / self-employment income above the threshold.",
            [_e("Medicare wages (sum of W-2 box 5)", f59["medicare_wages"]), _e("Additional Medicare Tax", f59["total"]),
             _e("Additional Medicare Tax withheld", f59["withheld_credit"], "goes to Form 1040 line 25c")])
    if f60["niit"]:
        add("Form 8960 (Net Investment Income Tax)", "Income above the NIIT threshold.",
            [_e("Net investment income", f60["net_investment_income"]), _e("Modified AGI", f60["magi"]), _e("Tax", f60["niit"])])

    ssas = [f for f in state.forms_1099 if isinstance(f, FormSSA1099)]
    if ssas:
        e = [_e("Form 1040 line 6a Social Security benefits (total box 5)", result["line_6a"]),
             _e("Form 1040 line 6b Taxable amount", result["line_6b"])]
        box6 = sum((f.box6_voluntary_withheld for f in ssas), D(0))
        if box6:
            e.append(_e("SSA-1099 box 6 federal tax withheld -> line 25b", box6))
        note = "Line 6b comes from the Social Security Benefits Worksheet. Leave line 6c (lump-sum election) unchecked."
        if result["filing_status"] == "mfs" and state.profile.lived_apart_from_spouse_all_year:
            note += " Check the box on line 6d: you are married filing separately and lived apart all year."
        add("Social Security Benefits (SSA-1099)", "You received Social Security benefits.", e, note)

    for f in result["form_8889"]:
        e = [_e("Line 2 Your own contributions", f["line_2"]), _e("Line 3 Contribution limit", f["line_3"],
             "includes any age 55 catch-up"),
             _e("Line 9 Employer contributions (W-2 box 12 code W)", f["line_9"]),
             _e("Line 13 HSA deduction -> Schedule 1 line 13", f["line_13"])]
        if f["line_14a"]:
            e += [_e("Line 14a Total distributions", f["line_14a"]), _e("Line 15 Qualified medical expenses", f["line_15"]),
                  _e("Line 16 Taxable distributions -> Schedule 1 line 8f", f["line_16"]),
                  _e("Line 17b Additional 20% tax -> Schedule 2 line 13c", f["line_17b"])]
        add(f"Form 8889 (Health Savings Accounts) - {f['owner']}", "You had an HSA.", e,
            "Check the self-only or family box on line 1. One Form 8889 for each spouse with an HSA.")

    rforms = [f for f in state.forms_1099 if isinstance(f, Form1099R)]
    if rforms:
        rows = {r["id"]: r for r in result.get("form_1099r", [])}
        e = []
        for f in rforms:
            r = rows.get(f.id, {})
            line = "4" if f.box7_ira_sep_simple else "5"
            flags = r.get("flags", [])
            note = "; ".join(flags)
            if "rollover" in flags or "G" in f.box7_codes:
                note = (note + "; " if note else "") + f"write 'Rollover' next to line {line}b"
            e.append(_e(f"\"{f.payer}\" (code {f.box7_codes}): box 1 gross -> line {line}a", f.box1_gross_distribution))
            e.append(_e(f"\"{f.payer}\": taxable -> line {line}b", r.get("taxable", 0), note))
            if f.box4_federal_withheld:
                e.append(_e(f"\"{f.payer}\": box 4 federal tax withheld -> line 25b", f.box4_federal_withheld))
        e.append({"where": "Payer name, EIN, account number; your name and SSN; boxes 3, 5-19",
                  "enter": "YOU type these from your 1099-R"})
        add("Form 1099-R (Distributions from Pensions, Annuities, Retirement Plans, IRAs)",
            "One per 1099-R. IRA distributions go to Form 1040 lines 4a/4b; pensions and annuities to 5a/5b.", e,
            f"Totals should be line 4a {_n(result['line_4a'])}, 4b {_n(result['line_4b'])}, "
            f"5a {_n(result['line_5a'])}, 5b {_n(result['line_5b'])}.")
    s2 = result.get("schedule_2", {})
    if s2.get("line_8_additional_tax_on_retirement_distributions"):
        amt = s2["line_8_additional_tax_on_retirement_distributions"]
        if s2.get("form_5329_required"):
            add("Form 5329 (Additional Taxes on Qualified Plans) and Schedule 2",
                "You owe the additional tax on an early distribution in a case that needs Form 5329.",
                [_e("Form 5329 Part I additional tax", amt, "then Schedule 2 line 5")],
                "Form 5329 result goes to Schedule 2 line 5; Schedule 2 line 21 totals other taxes and goes to "
                "Form 1040 line 23. Have a preparer check Form 5329.")
        else:
            add("Schedule 2 (Additional Taxes)", "You owe the 10% additional tax on an early distribution (code 1).",
                [_e("Line 5 Additional tax on IRAs or other tax-favored accounts", amt,
                    "check the box for 'not required' to attach Form 5329")],
                "When code 1 is correct on all your 1099-Rs, no exception is claimed and the 10% is owed on the full "
                "taxable amount, Form 5329 is usually not required: enter the tax directly on Schedule 2 line 5. "
                "Path: Schedule 2 line 5 -> Schedule 2 line 21 (total other taxes) -> Form 1040 line 23.")

    withheld_1099 = sum((getattr(f, "box4_federal_withheld", D(0)) + getattr(f, "box6_voluntary_withheld", D(0))
                         for f in state.forms_1099), D(0))
    pay = [_e("Line 25b Federal tax withheld from Forms 1099", withheld_1099,
              "The IRS tool only transcribes Form 1099-R; other 1099 withholding is entered in its withholding step")]
    if result["line_26"]:
        pay.append(_e("Line 26 Estimated tax payments and prior-year overpayment applied", result["line_26"]))
    if result["line_38"]:
        pay.append(_e("Line 38 Estimated tax penalty", result["line_38"], "Form 2210; already in the refund or balance"))
    if result["line_25c"] and f59["withheld_credit"] == 0:
        pay.append(_e("Line 25c Other withholding", result["line_25c"]))
    add("Form 1040: payments", "Withholding and estimated payments not coming from a W-2.", pay)

    checks = [("Form 1040", "9", "Total income", result["line_9"]), ("Form 1040", "11", "Adjusted gross income", result["line_11"]),
              ("Form 1040", "12e", f"{result['deduction_method'].capitalize()} deduction", result["line_12e"]),
              ("Form 1040", "12f", "Charitable deduction for non-itemizers", result["line_12f"]),
              ("Form 1040", "13a", "Additional deductions (Schedule 1-A)", result["line_13a"]),
              ("Form 1040", "13b", "QBI deduction", result["line_13b"]), ("Form 1040", "15", "Taxable income", result["line_15"]),
              ("Form 1040", "16", "Tax", result["line_16"]), ("Form 1040", "20", "Credits from Schedule 3", result["line_20"]), ("Form 1040", "23", "Other taxes", result["line_23"]),
              ("Form 1040", "24a and 24c", "Total tax", result["line_24a"]), ("Form 1040", "25d", "Total withholding", result["line_25d"]),
              ("Form 1040", "27a", "Earned income credit", result["line_27"]),
              ("Form 1040", "31", "Refundable credits and payments from Schedule 3", result["line_31"]),
              ("Form 1040", "32c", "Refundable credits (if line 32b is zero)", result["line_32c"]),
              ("Form 1040", "33", "Total payments", result["line_33"]),
              ("Form 1040", "34" if result["line_34"] else "37", "Refund" if result["line_34"] else "Amount you owe",
               result["line_34"] or result["line_37"])]
    if ssas:
        checks += [("Form 1040", "6a", "Social Security benefits", result["line_6a"]),
                   ("Form 1040", "6b", "Taxable Social Security", result["line_6b"])]
    if se["by_person"]:
        checks.append(("Schedule SE", "total", "Self-employment tax", se["total_se_tax"]))
    if sales or k1_gain or cap_dist:
        checks += [("Schedule D", "7", "Net short-term gain/(loss)", sd["net_short_term"]),
                   ("Schedule D", "15", "Net long-term gain/(loss)", sd["net_long_term"])]
    if f60["niit"]:
        checks.append(("Form 8960", "total", "Net investment income tax", f60["niit"]))
    checks = [{"form": f, "line": ln, "description": d, "expected": _n(v)} for f, ln, d, v in checks]

    guide = {
        "tax_year": result["tax_year"],
        "efile_status": "E-file from ArcaTax: not available yet, pending IRS approval.",
        "payments_and_next_steps": next_steps(result),
        "arcatax_does_not_file": "ArcaTax does not e-file or mail your return. It computed these numbers on your computer so you "
                                 "can enter them into the IRS's free tool or other software and check the totals.",
        "how_to_file": [
            "IRS Free File Fillable Forms (free electronic forms; you do all the typing and it e-files federal returns).",
            "Commercial or IRS Free File guided tax software, where you re-enter these figures.",
            "Mail: print the draft PDF (export_filing_packet, when a blank form for this year is available), sign it, and mail it per the IRS Form 1040 instructions.",
        ],
        "sections": sections,
        "check_figures": checks,
        "tips": [
            "In the IRS Free File Fillable Forms tool, enter negative amounts with a minus sign (no brackets).",
            "That tool does its own math. After entering everything, compare its totals with the check figures; if they differ, "
            "find the difference before filing (a typo, a form it requires, or something ArcaTax does not model).",
            "Form list and limits are taken from the IRS page for tax year 2025; confirm the 2026 list on IRS.gov.",
            "Line numbers are from the 2025 forms. Trust the labels on screen if a number has moved.",
        ],
        "not_computed_by_arcatax": result["warnings"][-1] if result.get("warnings") else "",
    }
    guide["markdown"] = render_markdown(guide)
    return guide


def next_steps(result: dict[str, Any]) -> list[str]:
    """Paying, extending, estimating, amending and what to carry into next year. ArcaTax never stores bank numbers."""
    out = []
    if result["line_37"]:
        out.append(f"Pay {result['line_37']:,.0f} by April 15, 2027: IRS Direct Pay, or a check to \"United States Treasury\" "
                   "with Form 1040-V and \"2026 Form 1040\" and your SSN on it.")
    if result["line_34"]:
        out.append("For direct deposit, type your routing and account numbers on lines 35b to 35d yourself. ArcaTax does "
                   "not ask for them or store them.")
    out.append(f"Need more time: Form 4868 by April 15, 2027 gives until October 15, 2027 to file, not to pay. On it: total "
               f"tax {result['line_24a']:,.0f}, payments {result['line_33']:,.0f}, balance to pay "
               f"{result['line_37']:,.0f}.")
    est = result["estimates_next_year"]
    if est["needed"]:
        out.append(f"2027 estimated tax (Form 1040-ES): {est['quarterly']:,.0f} on each of {', '.join(est['due_dates'])}. "
                   "This assumes 2027 withholding equals 2026's.")
    am = result["amendment"]
    if am:
        rows = "; ".join(f"{x['line']}: {x['as_filed']:,.0f} -> {x['correct']:,.0f}" for x in am["rows"])
        owe = (f"you owe {am['additional_owed']:,.0f} more" if am["additional_owed"]
               else f"your extra refund is {am['additional_refund']:,.0f}")
        out.append(f"Amending (Form 1040-X): {rows}. Result: {owe}.")
    c = result["carryforwards_to_next_year"]
    carried = [f"{label} {c[key]:,.0f}" for key, label in (("capital_loss_short_term", "short-term capital loss"),
                                                        ("capital_loss_long_term", "long-term capital loss"),
                                                        ("qbi_loss", "qualified business loss"),
                                                        ("charity_over_limit", "charitable gifts over the limit"))
               if c[key]]
    carried += [f"suspended passive loss {x['amount']:,.0f} ({x['source']} {x['index'] + 1})" for x in c["passive_losses"]]
    carried += [f"S corporation loss over basis {x['amount']:,.0f} (K-1 {x['index'] + 1})" for x in c["s_corp_basis_losses"]]
    if carried:
        out.append("Carry into 2027 and keep with your records: " + "; ".join(carried) + ".")
    return out


def render_markdown(g: dict[str, Any]) -> str:
    out = [f"# Filing guide - tax year {g['tax_year']}", "", f"**{g['arcatax_does_not_file']}**", "",
           g["efile_status"], "",
           "Ways to file: " + " ".join(f"({i}) {t}" for i, t in enumerate(g["how_to_file"], 1)), "",
           "Add the forms in this order (the IRS tool carries numbers between them):", ""]
    for s in g["sections"]:
        out += [f"### {s['step']}. {s['form']}", f"_{s['why_needed']}_", "", "| Where | Enter |", "|---|---:|"]
        for e in s["entries"]:
            enter = f"{e['enter']:,}" if isinstance(e["enter"], (int, float)) else e["enter"]
            note = f" _({e['note']})_" if e.get("note") else ""
            out.append(f"| {e['where']}{note} | {enter} |")
        if s.get("note"):
            out += ["", f"> {s['note']}"]
        out.append("")
    out += ["### Check figures (compare with what the IRS tool calculates)", "", "| Form | Line | What | Expected |", "|---|---|---|---:|"]
    out += [f"| {c['form']} | {c['line']} | {c['description']} | {c['expected']:,} |" for c in g["check_figures"]]
    out += ["", "**Paying, extensions and next year**", *[f"- {t}" for t in g["payments_and_next_steps"]]]
    out += ["", "**Tips**", *[f"- {t}" for t in g["tips"]]]
    return "\n".join(out)
