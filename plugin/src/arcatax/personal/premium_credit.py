"""Premium tax credit (Form 8962, 2026). Keys are the form's line numbers; monthly cells are "12a" to "23f"."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .schema import TaxReturnState

ZERO = Decimal("0")


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def applicable_figure(percent: int, rules: dict) -> Decimal:
    """Table 2 of the Instructions: straight-line between the band ends of Rev. Proc. 2025-25, to four places."""
    r = rules["premium_tax_credit"]
    for low, high, first, last in r["bands"]:
        if low <= percent < high:
            figure = first + (last - first) * (percent - low) / (high - low)
            return figure.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)
    return r["top_figure"]


def poverty_line(table: str, family: int, rules: dict) -> Decimal:
    first, each = rules["premium_tax_credit"]["poverty_line"][table]
    return Decimal(first + each * (family - 1))


def premium_credit(state: TaxReturnState, rules: dict, *, agi: Decimal, tax_exempt_interest: Decimal,
                   untaxed_social_security: Decimal, warnings: list[str]) -> dict[str, Any]:
    """Returns {"net" (Schedule 3 line 9), "repayment" (Schedule 2 line 1a), "lines"}."""
    out: dict[str, Any] = {"net": ZERO, "repayment": ZERO, "lines": {}}
    m, p = state.marketplace, state.profile
    if m is None or not m.periods:
        return out
    monthly: dict[int, list[Decimal]] = {}
    for period in m.periods:
        for month in period.months:
            sums = monthly.setdefault(month, [ZERO, ZERO, ZERO])
            sums[0] += period.premium
            sums[1] = max(sums[1], period.benchmark_premium)     # one benchmark per coverage family
            sums[2] += period.advance_payment
    monthly = {k: [_whole(x) for x in v] for k, v in sorted(monthly.items())}
    status = p.filing_status.value
    family = 1 + (status == "mfj") + len(p.dependents)
    modified = agi + tax_exempt_interest + untaxed_social_security
    dependents = _whole(m.dependents_modified_agi)
    income = max(ZERO, modified + dependents)
    line_4 = poverty_line(m.poverty_table, family, rules)
    over = income > line_4 * 4
    percent = 401 if over else int(income * 100 / line_4)
    lines: dict[str, Any] = {"1": family, "2a": modified, "2b": dependents, "3": income, "4": line_4, "5": percent}

    mfs_barred = status == "mfs" and not m.abuse_or_abandonment_exception
    if p.can_be_claimed_as_dependent:
        warnings.append("Someone else can claim you, so Marketplace payments are reconciled on their return, not yours.")
        return out
    advance = sum((v[2] for v in monthly.values()), ZERO)
    eligible = not (mfs_barred or over or (percent < 100 and not advance))
    if not eligible:
        why = ("married filing separately does not qualify" if mfs_barred
               else "household income is over 400% of the poverty line" if over
               else "household income is under the poverty line and no advance payments were made")
        warnings.append(f"No premium tax credit: {why}." + (" The whole advance payment is repaid." if advance else ""))
    elif percent < 100:
        warnings.append("Household income is under the poverty line. The credit assumes the Marketplace estimated at "
                        "least 100% when you enrolled, and that you meet the other conditions on Form 8962.")
    if state.adjustments.self_employed_health_insurance:
        warnings.append("Self-employed health insurance with Marketplace coverage needs the Publication 974 "
                        "calculation, which ArcaTax does not do. Check the deduction and Form 8962.")

    contribution = month_share = ZERO
    if eligible:
        figure = applicable_figure(percent, rules)
        contribution = _whole(income * figure)
        month_share = _whole(contribution / 12)
        lines |= {"7": figure, "8a": contribution, "8b": month_share}
    rows = list(monthly.values())
    annual = len(monthly) == 12 and all(v[:2] == rows[0][:2] for v in rows)
    credit = paid = ZERO
    if annual:
        a, b, f = (sum((v[i] for v in rows), ZERO) for i in range(3))
        d = max(ZERO, b - contribution) if eligible else ZERO
        credit, paid = (min(a, d) if eligible else ZERO), f
        lines |= ({"11a": a, "11b": b, "11c": contribution, "11d": d, "11e": credit} if eligible else {}) | {"11f": f}
    else:
        for month, (a, b, f) in monthly.items():
            line, d, e = 11 + month, ZERO, ZERO
            if eligible and a:
                d = max(ZERO, b - month_share)
                e = min(a, d)
                lines |= {f"{line}a": a, f"{line}b": b, f"{line}c": month_share, f"{line}d": d, f"{line}e": e}
            lines[f"{line}f"] = f
            credit, paid = credit + e, paid + f
    out["net"], out["repayment"] = max(ZERO, credit - paid), max(ZERO, paid - credit)
    lines |= {"24": credit, "25": paid}
    lines |= {"27": out["repayment"]} if out["repayment"] else {"26": out["net"]}
    out["lines"] = lines
    return out
