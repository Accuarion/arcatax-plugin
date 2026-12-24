"""Child and dependent care (Form 2441, 2026). Keys of the returned dicts are the form's line numbers."""
from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from typing import Any

from .schema import Owner, TaxReturnState

ZERO = Decimal("0")


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def applicable_rate(agi: Decimal, joint: bool, r: dict) -> Decimal:
    """Line 8: the 2026 phaseout schedule in the Instructions for Form 2441."""
    def steps(over: Decimal, size: int) -> Decimal:
        return (max(ZERO, over) / size).to_integral_value(rounding=ROUND_CEILING)

    rate = max(r["middle_rate"], r["top_rate"] - steps(agi - r["first_start"], r["first_step"]) / 100)
    second, size = (r["second_start_joint"], r["second_step_joint"]) if joint else (r["second_start"], r["second_step"])
    return max(r["floor_rate"], rate - steps(agi - second, size) / 100)


def qualifying_persons(state: TaxReturnState, warnings: list[str]) -> list[dict[str, Any]]:
    """The people entered who pass the age or disability test."""
    if state.dependent_care is None:
        return []
    born = {d.name.strip().lower(): d.birth_year for d in state.profile.dependents}
    out = []
    for p in state.dependent_care.persons:
        age = state.tax_year - born[p.name.strip().lower()] if p.name.strip().lower() in born else None
        if p.disabled:
            pass
        elif age is None:
            warnings.append(f"Care expenses for '{p.name}' are left out: that name is not among your dependents.")
            continue
        elif age > 13:
            warnings.append(f"Care expenses for '{p.name}' are left out: the child is 13 or older and not disabled.")
            continue
        elif age == 13:
            warnings.append(f"'{p.name}' turned 13 during the year: enter only expenses from before that birthday.")
        out.append({"name": p.name, "expenses": p.expenses, "disabled_over_12": bool(p.disabled and age and age > 12)})
    return out


def _unmarried_for_credit(state: TaxReturnState) -> bool:
    p = state.profile
    return p.filing_status.value != "mfs" or p.separated_last_six_months or p.lived_apart_from_spouse_all_year


def benefits(state: TaxReturnState, rules: dict, earned: dict[Owner, Decimal],
             warnings: list[str]) -> dict[str, Any] | None:
    """Part III: employer dependent care benefits (W-2 box 10). Line 26 is taxable and goes on Form 1040 line 1e."""
    r = rules["dependent_care"]
    received = _whole(sum((w.box10_dependent_care for w in state.w2s), ZERO))
    if not received:
        return None
    care = state.dependent_care
    status = state.profile.filing_status.value
    persons = qualifying_persons(state, [])
    spent = _whole(sum((p["expenses"] for p in persons), ZERO))
    forfeited = min(received, _whole(care.forfeited if care else ZERO))
    available = received - forfeited
    mine = _whole(_earned(state, r, earned, Owner.TAXPAYER, len(persons)))
    other = _whole(_earned(state, r, earned, Owner.SPOUSE, len(persons))) if status == "mfj" else mine
    cap = r["exclusion_mfs"] if status == "mfs" and not _unmarried_for_credit(state) else r["exclusion"]
    smallest = max(ZERO, min(available, spent, mine, other))
    excluded = min(smallest, Decimal(cap))
    if not persons:
        warnings.append("Your W-2 shows dependent care benefits (box 10). Enter the care expenses, or the whole "
                        "amount is taxed as wages.")
    return {"12": received, "14": forfeited, "15": available, "16": spent, "17": min(available, spent), "18": mine,
            "19": other, "20": smallest, "21": Decimal(cap), "23": available, "25": excluded,
            "26": max(ZERO, available - excluded)}


def _earned(state: TaxReturnState, r: dict, earned: dict[Owner, Decimal], owner: Owner, people: int) -> Decimal:
    amount = max(ZERO, earned.get(owner, ZERO))
    care = state.dependent_care
    if care is None:
        return amount
    months = care.student_or_disabled_months_spouse if owner == Owner.SPOUSE else care.student_or_disabled_months_taxpayer
    deemed = r["deemed_monthly_two"] if people >= 2 else r["deemed_monthly_one"]
    return max(amount, Decimal(months * deemed))


def credit(state: TaxReturnState, rules: dict, earned: dict[Owner, Decimal], part3: dict[str, Any] | None,
           *, agi: Decimal, tax_limit: Decimal, warnings: list[str]) -> dict[str, Any]:
    """Part II. Returns {"credit", "lines", "persons"}; lines is empty when there is nothing to report."""
    r = rules["dependent_care"]
    persons = qualifying_persons(state, warnings)
    lines: dict[str, Any] = dict(part3 or {})
    out = {"credit": ZERO, "lines": lines, "persons": persons}
    if not persons:
        return out
    status = state.profile.filing_status.value
    if not _unmarried_for_credit(state):
        warnings.append("No child and dependent care credit: married filing separately qualifies only if you lived "
                        "apart for the last six months.")
        return out
    limit = Decimal(r["expense_limit_two"] if len(persons) >= 2 else r["expense_limit_one"])
    spent = _whole(sum((p["expenses"] for p in persons), ZERO))
    used = lines.get("25", ZERO)
    if part3:
        lines |= {"27": limit, "28": used, "29": max(ZERO, limit - used), "30": max(ZERO, spent - used)}
        lines["31"] = min(lines["29"], lines["30"])
        eligible = lines["31"]
    else:
        eligible = min(spent, limit)
    mine = _whole(_earned(state, r, earned, Owner.TAXPAYER, len(persons)))
    other = _whole(_earned(state, r, earned, Owner.SPOUSE, len(persons))) if status == "mfj" else mine
    rate = applicable_rate(agi, status == "mfj", r)
    smallest = max(ZERO, min(eligible, mine, other))
    figured = _whole(smallest * rate)
    out["credit"] = max(ZERO, min(figured, tax_limit))
    lines |= {"3": eligible, "4": mine, "5": other, "6": smallest, "7": agi, "8": rate, "9a": figured, "9c": figured,
              "10": max(ZERO, tax_limit), "11": out["credit"]}
    if out["credit"]:
        warnings.append("Child and dependent care credit: list each care provider's name, address and identifying "
                        "number on Form 2441 Part I. Care paid to your spouse, the child's parent or your own "
                        "dependent does not count.")
    return out
