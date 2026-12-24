"""What sits around the Form 1040: the estimated tax penalty, AMT and kiddie tax flags, state refunds, next year's
estimates, the extension, the payment voucher, the amended-return comparison and what carries into next year.

Sources, read 2026-12-24:
- 2026 draft Form 2210, https://www.irs.gov/pub/irs-dft/f2210--dft.pdf
- IRS quarterly interest rates, https://www.irs.gov/payments/quarterly-interest-rates
- Form 1040-ES (2026), https://www.irs.gov/pub/irs-pdf/f1040es.pdf
- Rev. Proc. 2025-32 (AMT, kiddie tax), https://www.irs.gov/pub/irs-drop/rp-25-32.pdf
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ZERO = Decimal(0)


def _r(x: Decimal) -> Decimal:
    return Decimal(x).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _day(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def state_refund_taxable(refund, warnings: list[str]) -> Decimal:
    """Schedule 1 line 1: the State and Local Income Tax Refund Worksheet. A refund is income only if the tax it
    repays lowered last year's federal tax."""
    if refund is None or refund.amount <= 0 or not refund.itemized_last_year or refund.deducted_sales_tax:
        return ZERO
    missing = [n for n in ("last_year_itemized_total", "last_year_standard_deduction", "last_year_salt_paid",
                           "last_year_salt_deducted") if getattr(refund, n) is None]
    if missing:
        warnings.append("State refund: give last year's itemized total, standard deduction, state and local taxes paid and "
                        f"the amount deducted. Until then the whole refund of ${_r(refund.amount):,} is taxed.")
        return _r(refund.amount)
    lost_to_cap = max(ZERO, refund.last_year_salt_paid - refund.last_year_salt_deducted)
    taxable = max(ZERO, refund.amount - lost_to_cap)
    taxable = min(taxable, max(ZERO, refund.last_year_itemized_total - refund.last_year_standard_deduction))
    if refund.sales_tax_alternative:
        income_tax_edge = max(ZERO, refund.last_year_salt_deducted - refund.sales_tax_alternative)
        taxable = min(taxable, income_tax_edge)
    return _r(taxable)


def underpayment_penalty(state, rules: dict, status: str, current_tax: Decimal, withholding: Decimal,
                         warnings: list[str]) -> dict[str, Any]:
    """Form 2210, regular method with four equal installments (the annualized method is not modelled).

    ``current_tax`` is total tax less refundable credits (line 4). ``penalty`` goes on Form 1040 line 38 only when
    last year's tax is known; without it the figure is an upper bound that is shown as a warning."""
    cfg = rules["estimated_tax"]
    pay = state.payments
    prior_tax, prior_agi = pay.prior_year_total_tax, pay.prior_year_agi
    out: dict[str, Any] = {"current_year_tax": _r(current_tax), "withholding": _r(withholding), "penalty": ZERO,
                           "estimate": ZERO, "required_annual_payment": ZERO, "prior_year_known": prior_tax is not None}
    if current_tax - withholding < cfg["minimum_owed"] or prior_tax == 0:
        return out
    required = current_tax * cfg["current_year_share"]
    if prior_tax is not None:
        over = prior_agi is not None and prior_agi > cfg["high_agi"]["mfs" if status == "mfs" else "default"]
        if prior_agi is None:
            warnings.append("Form 2210: give last year's AGI. Above $150,000 ($75,000 married filing separately) the "
                            "safe harbor is 110% of last year's tax, not 100%.")
        required = min(required, prior_tax * (cfg["high_agi_share"] if over else Decimal(1)))
    out["required_annual_payment"] = _r(required)
    if required <= withholding:
        return out
    due = [_day(d) for d in cfg["due_dates"]]
    end = _day(cfg["payment_deadline"])
    # What was paid and when. Withholding counts as paid evenly on the four dates.
    paid: list[tuple[date, Decimal]] = [(d, withholding / 4) for d in due]
    if pay.estimated_payments_by_quarter:
        paid += list(zip(due, pay.estimated_payments_by_quarter))
    elif pay.estimated_tax_payments:
        paid += [(d, pay.estimated_tax_payments / 4) for d in due]
        warnings.append("Form 2210: estimated payments are assumed to be equal and on time. Give the amount paid for each "
                        "quarter (estimated_payments_by_quarter) to get the penalty right.")
    if pay.prior_year_overpayment_applied:
        paid.append((due[0], pay.prior_year_overpayment_applied))
    paid.sort(key=lambda p: p[0])
    owed = [[d, required / 4] for d in due]
    penalty = ZERO

    def interest(amount: Decimal, start: date, stop: date) -> Decimal:
        total, first = ZERO, start
        for period in cfg["rate_periods"]:
            last = _day(period["through"])
            if first >= stop:
                break
            if last <= first:
                continue
            upto = min(last, stop)
            total += amount * period["rate"] * (upto - first).days / Decimal(365)
            first = upto
        return total

    for when, amount in paid:          # each payment goes to the oldest unpaid installment first
        for part in owed:
            if amount <= 0:
                break
            use = min(part[1], amount)
            if use <= 0:
                continue
            penalty += interest(use, part[0], min(when, end))
            part[1] -= use
            amount -= use
    for d, left in owed:
        if left > 0:
            penalty += interest(left, d, end)
    penalty = _r(penalty)
    out["estimate"] = penalty
    if not penalty:
        return out
    if prior_tax is None:
        warnings.append(f"Estimated tax penalty (Form 2210) may be up to ${penalty:,}. It is not on line 38 because last "
                        "year's total tax and AGI are not entered; meeting that safe harbor removes it.")
    else:
        out["penalty"] = penalty
        warnings.append(f"Estimated tax penalty of ${penalty:,} is on line 38, figured as if paid by {end:%B %d, %Y}. "
                        "If income arrived unevenly, the annualized method (not modelled) can lower it.")
    return out


def amt_screen(state, rules: dict, status: str, *, taxable_income: Decimal, standard_used: bool, standard: Decimal,
               salt_deducted: Decimal, preferential: Decimal, regular_tax: Decimal, preferential_tax: Decimal,
               warnings: list[str]) -> dict[str, Any]:
    """A screening estimate of Form 6251. It never changes the tax; it says when AMT is likely owed."""
    cfg = rules["amt"]
    facts = state.tax_facts
    iso = facts.iso_bargain_element if facts else ZERO
    pab = facts.private_activity_bond_interest if facts else ZERO
    amti = taxable_income + (standard if standard_used else salt_deducted) + iso + pab
    key = status if status in ("mfj", "mfs") else ("mfj" if status == "qss" else "default")
    exemption = max(ZERO, cfg["exemption"][key]
                    - cfg["phaseout_rate"] * max(ZERO, amti - cfg["phaseout_start"][key]))
    base = max(ZERO, amti - exemption)
    top = cfg["rate_28_over"]["mfs" if status == "mfs" else "default"]

    def flat(x: Decimal) -> Decimal:
        return min(x, top) * cfg["low_rate"] + max(ZERO, x - top) * cfg["high_rate"]

    tentative = min(flat(base), flat(max(ZERO, base - preferential)) + preferential_tax)
    amount = _r(max(ZERO, tentative - regular_tax))
    if amount:
        warnings.append(f"Alternative minimum tax likely applies: a screening estimate is about ${amount:,} more tax. "
                        "ArcaTax does not complete Form 6251, so this is NOT in your total. Have a preparer figure it.")
    return {"amti_estimate": _r(amti), "tentative_minimum_tax_estimate": _r(tentative), "amt_estimate": amount}


def kiddie_tax_flag(state, rules: dict, unearned: Decimal, warnings: list[str]) -> bool:
    p = state.profile
    if p.taxpayer_birth_year is None:
        return False
    age = state.tax_year - p.taxpayer_birth_year
    child = age <= 17 or (age <= 23 and p.can_be_claimed_as_dependent)
    if not child or unearned <= rules["kiddie_tax"]["unearned_income_over"]:
        return False
    warnings.append(f"Kiddie tax may apply: unearned income is over ${_r(rules['kiddie_tax']['unearned_income_over']):,} "
                    "for a child or young student. Form 8615 is not completed, so the tax shown may be too low.")
    return True


def next_year_estimates(rules: dict, status: str, *, tax: Decimal, agi: Decimal, withholding: Decimal) -> dict[str, Any]:
    """Form 1040-ES for next year, using the safe harbor of this year's tax and assuming the same withholding."""
    cfg = rules["estimated_tax"]
    over = agi > cfg["high_agi"]["mfs" if status == "mfs" else "default"]
    harbor = tax * (cfg["high_agi_share"] if over else Decimal(1))
    required = min(harbor, tax * cfg["current_year_share"])
    short = required - withholding
    if tax - withholding < cfg["minimum_owed"] or short <= 0:
        return {"needed": False, "quarterly": ZERO, "annual": ZERO, "due_dates": []}
    quarterly = _r(short / 4 + Decimal("0.49"))
    return {"needed": True, "quarterly": quarterly, "annual": quarterly * 4,
            "safe_harbor": _r(harbor), "due_dates": [str(d) for d in cfg["next_due_dates"]]}


def amendment(filed, *, agi: Decimal, deductions: Decimal, taxable_income: Decimal, total_tax: Decimal,
              total_payments: Decimal) -> dict[str, Any] | None:
    """Form 1040-X columns: as filed, change, correct. Assumes any balance on the original was paid or refunded."""
    if filed is None:
        return None
    rows = []
    for label, was, now in (("Adjusted gross income", filed.agi, agi), ("Total deductions", filed.deductions, deductions),
                            ("Taxable income", filed.taxable_income, taxable_income),
                            ("Total tax", filed.total_tax, total_tax),
                            ("Total payments", filed.total_payments, total_payments)):
        rows.append({"line": label, "as_filed": _r(was), "change": _r(now - was), "correct": _r(now)})
    net = _r((total_tax - total_payments) - (filed.total_tax - filed.total_payments))
    return {"rows": rows, "additional_owed": max(ZERO, net), "additional_refund": max(ZERO, -net)}
