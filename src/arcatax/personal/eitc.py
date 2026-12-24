"""Earned income credit (Form 1040 line 27a), 2026. Amounts come from the `eitc` section of the rules file."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal("0")
QUALIFYING_RELATIONSHIPS = {
    "child", "son", "daughter", "stepchild", "stepson", "stepdaughter", "foster child", "grandchild", "grandson",
    "granddaughter", "sibling", "brother", "sister", "half brother", "half sister", "stepbrother", "stepsister",
    "niece", "nephew",
}


def table_credit(amount: Decimal, children: int, joint: bool, r: dict) -> Decimal:
    """The credit the IRS EIC Table shows for `amount`: the formula at the middle of the $50 band. The band where
    the credit reaches its maximum, and the one where it starts to phase out, show the maximum."""
    top = r["completed_phaseout_joint" if joint else "completed_phaseout"][children]
    if amount < 1 or amount >= top:
        return ZERO
    band = r["table_band"]
    low = (amount // band) * band
    mid = (max(low, Decimal(1)) + min(low + band, top)) / 2      # the last band stops at the income limit
    start = r["phaseout_start_joint" if joint else "phaseout_start"][children]
    if any(low <= point < low + band for point in (r["earned_income_amount"][children], start)):
        return Decimal(r["maximum_credit"][children])
    credit = min(r["maximum_credit"][children], r["credit_rate"][children] * mid)
    credit -= r["phaseout_rate"][children] * max(ZERO, mid - start)
    return max(ZERO, credit).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def qualifying_children(profile: Any, year: int) -> tuple[list, list[str]]:
    """Dependents who pass the relationship, age and residency tests, plus notes on the ones that did not."""
    births = [profile.taxpayer_birth_year]
    if profile.filing_status and profile.filing_status.value == "mfj":
        births.append(profile.spouse_birth_year)
    births = [b for b in births if b]
    kids, notes = [], []
    for d in profile.dependents:
        rel = d.relationship.strip().lower().replace("-", " ")
        age = year - d.birth_year
        if rel not in QUALIFYING_RELATIONSHIPS:
            if age < 19:
                notes.append(f"EITC: {d.name} is not counted because the relationship '{d.relationship}' is not one "
                             "the credit accepts (child, stepchild, foster child, sibling or their descendant).")
            continue
        younger = not births or d.birth_year > min(births)
        young = age < 19 or (age < 24 and d.full_time_student)
        if d.months_lived_with_you > 6 and (d.permanently_disabled or (young and younger)):
            kids.append(d)
    return kids, notes


def compute_eitc(state: Any, rules: dict, status: str, *, agi: Decimal, earned_income: Decimal,
                 investment_income: Decimal, warnings: list[str]) -> dict[str, Any]:
    r = rules["eitc"]
    prof, year = state.profile, state.tax_year
    out = {"credit": ZERO, "children": 0, "child_names": [], "earned_income": earned_income,
           "investment_income": investment_income, "combat_pay_included": ZERO, "possible_credit": ZERO}

    kids, notes = qualifying_children(prof, year)
    with_ssn = [d for d in kids if d.has_valid_ssn]
    n = min(len(with_ssn), 3)
    joint = status == "mfj"

    # Nontaxable combat pay (W-2 box 12 code Q) is an election per spouse; take whichever choice pays most.
    combat: dict[Any, Decimal] = {}
    for w in state.w2s:
        amount = sum((e.amount for e in w.box12 if e.code.upper() == "Q"), ZERO)
        if amount:
            combat[w.owner] = combat.get(w.owner, ZERO) + amount
    elections = [ZERO]
    for amount in combat.values():
        elections += [e + amount for e in elections]

    def credit_for(extra: Decimal) -> Decimal:
        earned = earned_income + extra
        credit = table_credit(earned, n, joint, r)
        start = r["phaseout_start_joint" if joint else "phaseout_start"][n]
        if agi != earned and agi >= start:           # EIC Worksheet: also look up AGI and take the smaller
            credit = min(credit, table_credit(agi, n, joint, r))
        return credit

    extra = max(elections, key=lambda e: (credit_for(e), -e))
    credit = credit_for(extra)
    if credit <= 0:
        return out

    if status == "mfs" and not (with_ssn and (prof.separated_last_six_months or prof.lived_apart_from_spouse_all_year)):
        return out
    if prof.can_be_claimed_as_dependent:
        return out
    if investment_income > r["investment_income_limit"]:
        warnings.append(f"No earned income credit: investment income is over ${r['investment_income_limit']:,}.")
        return out
    if n == 0:
        births = [prof.taxpayer_birth_year] + ([prof.spouse_birth_year] if joint else [])
        if not any(b and r["no_child_min_age"] <= year - b <= r["no_child_max_age"] for b in births):
            if not any(births):
                warnings.append("Earned income credit not figured: add your birth year to the filing profile.")
            return out

    warnings.extend(notes)
    out["possible_credit"] = credit
    if prof.eitc_requirements_met is not True:
        if prof.eitc_requirements_met is None:
            warnings.append(
                f"You may qualify for an earned income credit of ${credit:,}. It is NOT included until you confirm: "
                "you (and your spouse) have Social Security numbers valid for work, were U.S. citizens or resident "
                "aliens all year, lived in the U.S. more than half the year, do not file Form 2555, cannot be claimed "
                "as someone else's qualifying child, and have no IRS ban on claiming the credit.")
        return out

    out.update(credit=credit, children=n, child_names=[d.name for d in with_ssn][:3], combat_pay_included=extra)
    warnings.append(
        "Earned income credit: ministers, church employees, statutory employees, inmate wages and disability "
        "retirement pay are not handled. If the IRS reduced or denied this credit before, attach Form 8862.")
    return out
