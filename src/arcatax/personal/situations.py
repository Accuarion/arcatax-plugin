"""Less common items: household employees (Schedule H), tips and wages with no Social Security tax taken out (Forms 4137
and 8919), nondeductible IRA basis (Form 8606), canceled debt (Form 982), adoption (Form 8839), the credit for the
elderly (Schedule R) and the home EV charger credit (Form 8911)."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .schema import Owner, TaxReturnState

ZERO = Decimal(0)


def _whole(v: Decimal) -> Decimal:
    return v.quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _d(v: Any) -> Decimal:
    return Decimal(str(v))


def household_tax(state: TaxReturnState, rules: dict[str, Any], warnings: list[str]) -> dict[str, Any] | None:
    h, r = state.household_employer, rules["household_employment"]
    if h is None:
        return None
    fica = _whole(h.social_security_wages * _d(r["fica_rate"]))
    futa = ZERO
    if h.paid_1000_in_a_quarter:
        rate = r["futa_rate"] if h.state_unemployment_paid_on_time else r["futa_rate_without_state_credit"]
        futa = _whole(h.futa_wages * _d(rate))
        warnings.append("Schedule H: some states reduce the federal unemployment credit (California for 2026). Check "
                        "the Schedule H instructions for your state.")
    withheld = _whole(h.federal_income_tax_withheld)
    return {"wages": _whole(h.social_security_wages), "fica": fica, "withheld": withheld, "futa": futa,
            "total": fica + withheld + futa}


def uncollected_wages(state: TaxReturnState, rules: dict[str, Any], ss_wages: dict[Owner, Decimal]) -> list[dict[str, Any]]:
    """Unreported tips (Form 4137) and wages treated as contract pay (Form 8919): the employee share of the tax."""
    ss, medicare = rules["social_security"], rules["medicare"]
    used, out = dict(ss_wages), []
    for w in state.wages_without_withholding:
        room = max(ZERO, _d(ss["wage_base"]) - used[w.owner])
        social = _whole(min(w.amount, room) * _d(ss["self_employed_rate"]) / 2)
        used[w.owner] += w.amount
        tax = social + _whole(w.amount * _d(medicare["employee_rate"]))
        out.append({"owner": w.owner.value, "kind": w.kind, "wages": _whole(w.amount), "tax": tax})
    return out


def ira_basis(state: TaxReturnState, warnings: list[str]) -> list[dict[str, Any]]:
    """Form 8606 Parts I and II: the part of this year's distributions and conversions that is your own basis back."""
    out = []
    for x in state.ira_basis:
        basis = x.basis_from_earlier_years + x.nondeductible_contributions
        moved = x.distributions + x.conversions
        pool = x.year_end_value + moved
        ratio = min(Decimal(1), basis / pool) if pool > 0 else ZERO
        tax_free = min(basis, _whole(moved * ratio)) if moved else ZERO
        out.append({"owner": x.owner.value, "basis": _whole(basis), "year_end_value": _whole(x.year_end_value),
                    "distributions": _whole(x.distributions), "conversions": _whole(x.conversions),
                    "nontaxable": tax_free, "taxable": _whole(moved) - tax_free,
                    "basis_carried_forward": _whole(basis) - tax_free})
    if out:
        warnings.append("Form 8606: enter the basis carried forward on next year's return. Do not also lower the "
                        "taxable amount on the 1099-R yourself.")
    return out


def canceled_debt(state: TaxReturnState, warnings: list[str]) -> dict[str, Any] | None:
    total = excluded = ZERO
    rows = []
    for x in state.canceled_debts:
        amount = _whole(x.amount)
        if x.exclusion == "insolvency":
            out = min(amount, _whole(x.insolvent_by))
        elif x.exclusion in ("bankruptcy", "principal_residence"):
            out = amount
        else:
            out = ZERO
        total, excluded = total + amount, excluded + out
        rows.append({"amount": amount, "exclusion": x.exclusion, "excluded": out})
    if not rows:
        return None
    if excluded:
        warnings.append("Form 982: canceled debt left out of income can reduce your basis and loss carryovers "
                        "(Part II). Complete that part yourself.")
    return {"debts": rows, "total": total, "excluded": excluded, "income": total - excluded}


def elderly_credit(state: TaxReturnState, rules: dict[str, Any], *, agi: Decimal, nontaxable_benefits: Decimal,
                   tax: Decimal) -> Decimal:
    """Schedule R for filers 65 or older (the under-65 disability route is not handled)."""
    p, r = state.profile, rules["elderly_credit"]
    status = p.filing_status.value
    ages = [p.taxpayer_birth_year] + ([p.spouse_birth_year] if status == "mfj" else [])
    old = sum(1 for born in ages if born and state.tax_year - born >= 65)
    if not old:
        return ZERO
    kind = "mfs" if status == "mfs" else ("mfj_both" if old == 2 else "mfj_one") if status == "mfj" else "single"
    base = _d(r["base"][kind])
    floor = _d(r["agi_floor"]["mfj" if status == "mfj" else "mfs" if status == "mfs" else "single"])
    left = base - nontaxable_benefits - max(ZERO, agi - floor) / 2
    return min(_whole(max(ZERO, left) * _d(r["rate"])), max(ZERO, tax))


def adoption(state: TaxReturnState, rules: dict[str, Any], agi: Decimal, warnings: list[str]) -> dict[str, Any] | None:
    r = rules["adoption_credit"]
    if not state.adoptions:
        return None
    share = min(Decimal(1), max(ZERO, agi - _d(r["phaseout_start"])) / _d(r["phaseout_range"]))
    status = state.profile.filing_status.value
    total = refundable = ZERO
    for a in state.adoptions:
        limit = max(ZERO, _d(r["limit"]) - a.claimed_in_earlier_years)
        base = limit if a.special_needs else min(limit, a.expenses)
        credit = _whole(base * (1 - share))
        total += credit
        refundable += min(credit, _d(r["refundable_limit"]))
    if status == "mfs":
        total = refundable = ZERO
        warnings.append("The adoption credit is not allowed when married filing separately.")
    return {"total": total, "refundable": refundable, "nonrefundable": total - refundable}


def charger_credit(state: TaxReturnState, rules: dict[str, Any], tax: Decimal, warnings: list[str]) -> Decimal:
    c, r = state.ev_charger, rules["ev_charger_credit"]
    if c is None:
        return ZERO
    if c.placed_in_service > r["last_day"] or not c.eligible_census_tract:
        warnings.append("The EV charger credit needs the charger in service by June 30, 2026 in an eligible census "
                        "tract. No credit was taken.")
        return ZERO
    return min(_whole(c.cost * _d(r["rate"])), _d(r["limit"]), max(ZERO, tax))
