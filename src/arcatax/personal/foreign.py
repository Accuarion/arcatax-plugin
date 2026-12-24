"""The foreign earned income exclusion (Form 2555) and the foreign tax credit with its limit (Form 1116).

Not handled: the housing deduction for the self-employed, the adjustments Form 1116 makes to foreign qualified
dividends and capital gains, interest expense apportionment, AMT, and the carryback year."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .schema import TaxReturnState

ZERO = Decimal(0)


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def exclusion(state: TaxReturnState, rules: dict[str, Any], year: int) -> list[dict[str, Any]]:
    """One row per person claiming Form 2555: the income and housing amounts left out."""
    r = rules["foreign_earned_income"]
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days_in_year = 366 if leap else 365
    out = []
    for f in state.foreign_earned_income:
        part = Decimal(f.qualifying_days) / days_in_year
        earned = _whole(f.foreign_earned_income)
        limit = _whole(Decimal(r["limit"]) * part)
        base = _whole(Decimal(r["limit"]) * Decimal(str(r["housing_base_pct"])) * part)
        cap = f.housing_limit or Decimal(r["limit"]) * Decimal(str(r["housing_limit_pct"]))
        housing = max(ZERO, min(_whole(f.housing_expenses), _whole(cap * part)) - base)
        housing = min(housing, earned) if f.employee else ZERO
        income = min(limit, max(ZERO, earned - housing))
        out.append({"owner": f.owner.value, "days": f.qualifying_days, "earned": earned, "limit": limit,
                    "housing_base": base, "housing_exclusion": housing, "income_exclusion": income,
                    "total": income + housing})
    return out


def credit_1116(state: TaxReturnState, *, tax: Decimal, taxable_income: Decimal, gross_income: Decimal,
                deductions: Decimal, statement_tax: Decimal) -> dict[str, Any] | None:
    """Each category is limited to the US tax on its own foreign income (section 904). Excess tax carries 10 years."""
    f = state.foreign_tax
    if f is None:
        return None
    rows, total = [], ZERO
    passive_tax = f.passive_tax_paid if f.passive_tax_paid is not None else statement_tax
    for name, income, paid, carried in (("passive", f.passive_income, passive_tax, f.passive_carryover),
                                        ("general", f.general_income, f.general_tax_paid, f.general_carryover)):
        if not (income or paid or carried):
            continue
        share = min(Decimal(1), income / gross_income) if gross_income > 0 else ZERO
        foreign_taxable = max(ZERO, income - deductions * share)
        ratio = min(Decimal(1), foreign_taxable / taxable_income) if taxable_income > 0 else ZERO
        limit = _whole(tax * ratio)
        available = _whole(paid + carried)
        allowed = min(available, limit)
        total += allowed
        rows.append({"category": name, "gross_income": _whole(income), "taxable_income": _whole(foreign_taxable),
                     "tax_paid": _whole(paid), "carryover_in": _whole(carried), "limit": limit, "credit": allowed,
                     "carryover_out": available - allowed})
    return {"categories": rows, "credit": min(total, tax)}
