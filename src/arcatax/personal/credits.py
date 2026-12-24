"""Education credits (Form 8863) and the saver's credit (Form 8880), 2026. Keys are the forms' line numbers."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .schema import Owner, TaxReturnState

ZERO = Decimal("0")
DEFERRAL_CODES = {"D", "E", "F", "G", "H", "S", "AA", "BB", "EE"}   # W-2 box 12 elective deferrals


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def education(state: TaxReturnState, rules: dict, *, agi: Decimal, tax_limit: Decimal,
              warnings: list[str]) -> dict[str, Any]:
    """Returns {"refundable", "nonrefundable", "lines", "students"}; lines is empty when there is nothing to report."""
    r = rules["education_credits"]
    out: dict[str, Any] = {"refundable": ZERO, "nonrefundable": ZERO, "lines": {}, "students": []}
    ed, p = state.education, state.profile
    if ed is None or not any(x.expenses for x in ed.students):
        return out
    status = p.filing_status.value
    if status == "mfs" or p.can_be_claimed_as_dependent:
        warnings.append("No education credit: it is not allowed when married filing separately, or when someone else "
                        "can claim you as a dependent.")
        return out
    joint = status == "mfj"
    limit, band = (r["magi_limit_joint"], r["magi_band_joint"]) if joint else (r["magi_limit"], r["magi_band"])
    room = Decimal(limit) - agi
    if room <= 0:
        warnings.append("No education credit: income is over the limit.")
        return out
    fraction = min(Decimal(1), room / band).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    aotc_total = llc_expenses = ZERO
    for s in ed.students:
        paid = _whole(s.expenses)
        if not paid:
            continue
        if s.american_opportunity_eligible:
            expenses = min(paid, Decimal(r["aotc_expense_limit"]))
            over = max(ZERO, expenses - r["aotc_full_rate_expenses"])
            quarter = _whole(over * r["aotc_partial_rate"])
            total = quarter + r["aotc_full_rate_expenses"] if over else expenses
            aotc_total += total
            out["students"].append({"name": s.name, "27": expenses, "28": over, "29": quarter, "30": total})
        else:
            llc_expenses += paid
            out["students"].append({"name": s.name, "31": paid})
    age = None if p.taxpayer_birth_year is None else state.tax_year - p.taxpayer_birth_year
    barred = ed.refundable_part_barred
    if barred is None:
        barred = not joint and age is not None and age < 24
        if barred and aotc_total:
            warnings.append("The refundable part of the American opportunity credit is left out because you are under "
                            "24. If the under-24 conditions on Form 8863 line 7 do not apply to you, say so.")
    line_7 = _whole(aotc_total * fraction)
    refundable = ZERO if barred else _whole(line_7 * r["aotc_refundable_rate"])
    line_9 = line_7 - refundable
    line_11 = min(llc_expenses, Decimal(r["llc_expense_limit"]))
    line_12 = _whole(line_11 * r["llc_rate"])
    line_18 = _whole(line_12 * fraction)
    credit = max(ZERO, min(line_9 + line_18, tax_limit))
    out |= {"refundable": refundable, "nonrefundable": credit, "barred": barred}
    if not refundable and not credit:
        return out
    out["lines"] = {"1": aotc_total, "2": Decimal(limit), "3": agi, "4": room, "5": Decimal(band), "6": fraction,
                    "7": line_7, "8": refundable, "9": line_9, "10": llc_expenses, "11": line_11, "12": line_12,
                    "13": Decimal(limit), "14": agi, "15": room, "16": Decimal(band), "17": fraction, "18": line_18,
                    "19": credit}
    return out


def _born_in_time(state: TaxReturnState, born: int | None, rules: dict) -> bool:
    return born is None or born <= rules["savers_credit"]["born_no_later_than"]


def contributions(state: TaxReturnState, owner: Owner) -> tuple[Decimal, Decimal]:
    """Form 8880 lines 1 and 2 for one person."""
    a, rs = state.adjustments, state.retirement_savings
    mine = owner == Owner.TAXPAYER
    ira = a.ira_contribution_taxpayer if mine else a.ira_contribution_spouse
    if rs is not None:
        ira += rs.roth_ira_taxpayer if mine else rs.roth_ira_spouse
    deferred = sum((b.amount for w in state.w2s if w.owner == owner for b in w.box12
                    if b.code.upper() in DEFERRAL_CODES), ZERO)
    if mine:
        deferred += a.solo_401k_employee_deferral
    return _whole(ira), _whole(deferred)


def savers_rate(agi: Decimal, status: str, rules: dict) -> Decimal:
    table = rules["savers_credit"]["agi_limits"]
    limits = table.get(status, table["default"])
    for top, rate in zip(limits, rules["savers_credit"]["rates"]):
        if agi <= top:
            return rate
    return ZERO


def savers(state: TaxReturnState, rules: dict, *, agi: Decimal, tax_limit: Decimal,
           warnings: list[str]) -> dict[str, Any]:
    """Returns {"credit", "lines"}. Nothing is claimed until `retirement_savings` records the answers it needs."""
    out: dict[str, Any] = {"credit": ZERO, "lines": {}}
    rs, p = state.retirement_savings, state.profile
    status = p.filing_status.value
    rate = savers_rate(agi, status, rules)
    people = [(Owner.TAXPAYER, "a", p.taxpayer_birth_year)]
    if status == "mfj":
        people.append((Owner.SPOUSE, "b", p.spouse_birth_year))
    if not rate or p.can_be_claimed_as_dependent or not any(sum(contributions(state, o)) for o, _, _ in people):
        return out
    if rs is None:
        warnings.append("You may qualify for the saver's credit. It is not included until you confirm whether you were "
                        "a full-time student and what retirement distributions you took since 2024.")
        return out
    most = Decimal(rules["savers_credit"]["contribution_limit"])
    taken = _whole(rs.distributions)
    lines: dict[str, Any] = {}
    total = ZERO
    for owner, col, born in people:
        student = rs.student_taxpayer if owner == Owner.TAXPAYER else rs.student_spouse
        if student or not _born_in_time(state, born, rules):
            continue
        ira, deferred = contributions(state, owner)
        net = max(ZERO, ira + deferred - taken)
        allowed = min(net, most)
        lines |= {f"1_{col}": ira, f"2_{col}": deferred, f"3_{col}": ira + deferred, f"4_{col}": taken,
                  f"5_{col}": net, f"6_{col}": allowed}
        total += allowed
    if not total:
        return out
    figured = _whole(total * rate)
    out["credit"] = max(ZERO, min(figured, tax_limit))
    if not out["credit"]:
        return out                      # other credits already used the tax: nothing to attach
    out["lines"] = lines | {"7": total, "8": agi, "9": rate, "10": figured, "11": max(ZERO, tax_limit),
                            "12": out["credit"]}
    return out
