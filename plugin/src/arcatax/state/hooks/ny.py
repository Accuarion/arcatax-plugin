"""New York rules that formulas cannot express: the supplemental (recapture) tax and the household credit tables."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

ZERO = Decimal(0)


def supplemental_tax(schedule_tax, taxable, agi, worksheets, top_rate, start, span, top_agi):
    """IT-201 tax computation worksheets for New York AGI over ``start``; below that, the rate schedule tax."""
    if agi <= start:
        return schedule_tax
    if agi > top_agi:
        return taxable * top_rate

    def phased(excess: Decimal) -> Decimal:
        return (min(max(excess, ZERO), span) / span).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    if taxable <= worksheets["flat_up_to"]:
        flat = taxable * worksheets["flat_rate"]
        return schedule_tax + (flat - schedule_tax) * phased(agi - start)
    for up_to, threshold, base, increment in worksheets["steps"]:
        if up_to is None or taxable <= up_to:
            return schedule_tax + base + increment * phased(agi - threshold)
    return taxable * top_rate


def household_credit(income, persons, rows):
    """rows: [income up to, credit for one person, added per further person]; over the last row, no credit."""
    for up_to, first, extra in rows:
        if income <= up_to:
            return first + extra * (persons - 1)
    return ZERO


HOOKS = {"ny_supplemental_tax": supplemental_tax, "ny_household_credit": household_credit}
