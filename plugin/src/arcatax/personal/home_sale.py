"""Selling your main home (section 121; IRS Publication 523).

The gain up to $250,000, or $500,000 on a joint return, is left out when the home was owned and lived in for at least 24
months of the last 5 years and no other sale was excluded in the last 2. Not handled: the surviving spouse, military and
other suspensions of the 5-year period, a home got by like-kind exchange, and installment sales."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .schema import HomeSale

ZERO = Decimal(0)
LIMIT, JOINT_LIMIT, NEEDED = Decimal(250000), Decimal(500000), 24


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def compute(h: HomeSale, filing_status: str) -> dict[str, Any]:
    price, cost = _whole(h.sales_price), _whole(h.cost_and_improvements - h.depreciation_after_may_1997
                                                + h.selling_expenses)
    gain = price - cost
    joint = filing_status == "mfj"
    limit = JOINT_LIMIT if joint and h.spouse_also_qualifies else LIMIT
    months = min(h.months_owned, h.months_lived_in)
    qualifies = months >= NEEDED and not h.excluded_another_sale_in_2_years
    if not qualifies:                               # a move for work, health or an unforeseen event: a share of the limit
        if h.reduced_exclusion_reason:
            if h.excluded_another_sale_in_2_years:
                months = min(months, h.months_since_other_sale)
            limit = _whole(limit * min(months, NEEDED) / NEEDED)
        else:
            limit = ZERO
    recaptured = max(ZERO, min(gain, _whole(h.depreciation_after_may_1997)))        # never excluded; 25% at most
    rest = max(ZERO, gain - recaptured)
    nonqualified = _whole(rest * min(h.nonqualified_months, h.months_owned) / h.months_owned) if h.months_owned else ZERO
    excluded = min(rest - nonqualified, limit)
    taxable = max(ZERO, gain) - excluded
    term = "long" if h.months_owned > 12 else "short"
    reported = bool(taxable or h.received_1099_s)
    adjustment = -excluded if gain > 0 else -gain            # a loss on your own home is not deductible
    return {"gain": gain, "excluded": excluded, "taxable": taxable, "term": term, "reported": reported,
            "unrecaptured_1250": recaptured if term == "long" else ZERO,
            "row": {"proceeds": price, "basis": cost, "code": ("H" if gain > 0 else "L") if adjustment else "",
                    "adjustment": adjustment}}
