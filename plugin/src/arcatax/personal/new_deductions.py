"""Schedule 1-A tips, overtime and car loan interest (2025-2028), and the student loan interest limit.

Schedule 1-A comes off after AGI, so none of it changes AGI-based credits or phaseouts. Amounts and rounding follow
the 2026 draft Schedule 1-A, https://www.irs.gov/pub/irs-dft/f1040s1a--dft.pdf (read 2026-12-24).
"""

from __future__ import annotations

from decimal import ROUND_CEILING, ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal(0)


def _r(x: Decimal) -> Decimal:
    return x.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _phased(amount: Decimal, magi: Decimal, threshold: Decimal, per_1000: Decimal, rounding: str) -> Decimal:
    """``amount`` less ``per_1000`` for each $1,000 of MAGI over ``threshold``."""
    over = max(ZERO, magi - threshold)
    steps = (over / 1000).to_integral_value(rounding=rounding)
    return max(ZERO, amount - steps * per_1000)


def _w2_box12(state, code: str) -> Decimal:
    return sum((e.amount for w in state.w2s for e in w.box12 if e.code.upper() == code), ZERO)


def schedule_1a(state, rules: dict, status: str, magi: Decimal, business_profit: Decimal,
                sstb_names: list[str], warnings: list[str]) -> dict[str, Any]:
    """Lines 15 (tips), 27 (overtime) and 36 (car loan). The senior part (line 43) is worked out by the engine."""
    nd = state.new_deductions
    cfg = rules["new_deductions"]
    joint = "mfj" if status == "mfj" else "default"
    w2_tips = _w2_box12(state, "TP")
    w2_overtime = _w2_box12(state, "TT")
    own_tips = nd.self_employed_tips if nd else ZERO
    if own_tips:
        allowed = min(own_tips, max(ZERO, business_profit))
        if sstb_names:
            allowed = ZERO
            warnings.append("Tips earned in a specified service business do not qualify for the tips deduction, so your "
                            "self-employment tips are left out. If they were earned in another business, ask a preparer.")
        elif allowed < own_tips:
            warnings.append("Self-employment tips count only up to the business's net profit.")
        own_tips = allowed
    tips = _r(w2_tips + (nd.tips_not_on_w2 if nd else ZERO) + own_tips)
    overtime = _r(w2_overtime + (nd.overtime_not_on_w2 if nd else ZERO))
    interest = _r(nd.car_loan_interest if nd else ZERO)

    out = {"tips_entered": tips, "overtime_entered": overtime, "car_loan_interest_entered": interest,
           "magi": _r(magi), "tips": ZERO, "overtime": ZERO, "car_loan": ZERO}
    if (tips or overtime) and status == "mfs":
        warnings.append("Married filing separately: the tips and overtime deductions are not allowed.")
    else:
        for key, amount, part in (("tips", tips, cfg["tips"]), ("overtime", overtime, cfg["overtime"])):
            if amount:
                cap = part["max"][joint]
                out[key] = _r(_phased(min(amount, cap), magi, part["threshold"][joint], part["per_1000"], ROUND_FLOOR))
    if interest:
        if nd.vehicle_qualifies is True:
            part = cfg["car_loan"]
            out["car_loan"] = _r(_phased(min(interest, part["max"]), magi, part["threshold"][joint],
                                         part["per_1000"], ROUND_CEILING))
        elif nd.vehicle_qualifies is None:
            warnings.append("Car loan interest is entered but the vehicle is not confirmed as qualifying, so nothing is "
                            "deducted for it yet.")
    if out["tips"] or out["overtime"]:
        warnings.append("The tips and overtime deductions need a Social Security number valid for work, and tips must come "
                        "from an occupation on the IRS list. Overtime counts only the extra half of time-and-a-half.")
        if state.adjustments.other_adjustments:
            warnings.append("Check 'other adjustments': if it holds a tips, overtime or car loan amount you entered earlier, "
                            "remove it, or it is deducted twice.")
    out["total"] = out["tips"] + out["overtime"] + out["car_loan"]
    return out


def student_loan_interest(paid: Decimal, magi: Decimal, status: str, claimed_as_dependent: bool, rules: dict,
                          warnings: list[str]) -> Decimal:
    """Schedule 1 line 21 from the interest paid (Form 1098-E box 1). ``magi`` is AGI before this deduction."""
    if paid <= 0:
        return ZERO
    if status == "mfs" or claimed_as_dependent:
        warnings.append("Student loan interest is not deductible when married filing separately or when someone can claim "
                        "you as a dependent.")
        return ZERO
    cfg = rules["student_loan_interest"]
    joint = "mfj" if status == "mfj" else "default"
    base = min(paid, cfg["max"])
    share = min(Decimal(1), max(ZERO, magi - cfg["phaseout_start"][joint]) / cfg["phaseout_range"][joint])
    share = share.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    return _r(base - base * share)
