"""Turns the assets listed on each Schedule C business and rental into that activity's depreciation line."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..core import depreciation
from .schema import Form1099NEC, TaxReturnState

ZERO = Decimal(0)


def business_sales(state: TaxReturnState, detail: dict[str, Any]) -> dict[str, Any]:
    """Form 4797 for assets sold by Schedule C businesses and rentals: the ordinary amount (Schedule 1 line 4), the
    long-term capital gain (Schedule D line 11), each activity's ordinary amount for QBI, what is investment income
    (from rentals) and the unrecaptured section 1250 gain."""
    rows = {key: d["assets"] for key, d in detail.items()}
    rentals = {key for key, d in detail.items() if d["kind"] == "schedule_e"}
    ordinary = {key: sum((r["ordinary_gain"] for r in v), ZERO) for key, v in rows.items()}
    s1231 = {key: sum((r["gain_1231"] for r in v), ZERO) for key, v in rows.items()}
    net = sum(s1231.values(), ZERO)
    total = sum(ordinary.values(), ZERO)
    capital = ZERO
    if net < 0:                                     # a net section 1231 loss is ordinary
        total += net
        for key in ordinary:
            ordinary[key] += s1231[key]
    elif net > 0:                                   # a net gain is capital, after the five-year loss lookback
        back = min(net, state.carryovers.section_1231_losses_prior_5_years)
        capital, total = net - back, total + back
        gains = sum((max(ZERO, v) for v in s1231.values()), ZERO)
        for key in ordinary:
            ordinary[key] += back * max(ZERO, s1231[key]) / gains
    gains = sum((max(ZERO, v) for v in s1231.values()), ZERO)
    share = sum((max(ZERO, s1231[k]) for k in rentals), ZERO) / gains if gains else ZERO
    recapture = sum((r["unrecaptured_1250"] for v in rows.values() for r in v), ZERO)
    return {"ordinary": total, "capital": capital, "by_business": ordinary,
            "rental_capital": capital * share, "rental_ordinary": sum((ordinary[k] for k in rentals), ZERO),
            "unrecaptured_1250": min(recapture, capital),
            "properties": [{"description": r["description"], "acquired": r["placed_in_service"],
                            "ordinary": r["ordinary_gain"], "gain_1231": r["gain_1231"], **r["sale"]}
                           for v in rows.values() for r in v if r["sold"]],
            "lookback": min(max(net, ZERO), state.carryovers.section_1231_losses_prior_5_years),
            "sold": any(r["sold"] for v in rows.values() for r in v)}


def disposed(x: Any, year: int) -> bool:
    """A rental with everything on its asset list sold this year: its suspended passive losses are released."""
    return bool(x.assets) and all(a.sold_on and a.sold_on.year == year for a in x.assets)


def apply(state: TaxReturnState) -> tuple[TaxReturnState, dict[str, Any], list[str]]:
    """(a copy of ``state`` with the depreciation lines filled in, detail by activity id, warnings).

    An activity with no assets keeps the figure the user typed. Applying twice changes nothing."""
    owners = [("schedule_c", b) for b in state.schedule_c] + [("schedule_e", p) for p in state.schedule_e] \
        + [("schedule_f", f) for f in state.schedule_f]
    flat = [a for _, x in owners for a in x.assets]
    if not flat and not any(b.section_179_carryover for b in (*state.schedule_c, *state.schedule_f)):
        return state, {}, []
    state = state.model_copy(deep=True)
    owners = [("schedule_c", b) for b in state.schedule_c] + [("schedule_e", p) for p in state.schedule_e] \
        + [("schedule_f", f) for f in state.schedule_f]
    warnings: list[str] = []
    for kind, x in owners:
        if kind == "schedule_e" and any(a.section_179 for a in x.assets):
            warnings.append(f"'{x.property_description}': Section 179 on a rental is not supported; it was left off.")
            x.assets = [a.model_copy(update={"section_179": ZERO}) for a in x.assets]
    rows, more = depreciation.compute([a for _, x in owners for a in x.assets], state.tax_year)
    warnings += more
    by_id, i = {}, 0
    for kind, x in owners:
        carry = x.section_179_carryover if kind != "schedule_e" else ZERO
        if x.assets or carry:
            by_id[x.id] = {"kind": kind, "assets": rows[i:i + len(x.assets)], "carryover_in": carry,
                           "carryover_used": ZERO, "carried": ZERO}
            i += len(x.assets)

    carry_total = sum((d["carryover_in"] for d in by_id.values()), ZERO)
    if carry_total or any(r["section_179"] for r in rows):
        nec = sum((f.box1_nonemployee_comp for f in state.forms_1099 if isinstance(f, Form1099NEC)), ZERO)
        income = sum((w.box1_wages for w in state.w2s), ZERO) + nec      # wages plus Schedule C profit
        for b in state.schedule_c:
            income += b.gross_receipts - b.returns_and_allowances - b.cost_of_goods_sold + b.other_income
            income -= sum((getattr(b.expenses, f) for f in type(b.expenses).model_fields
                           if f != "depreciation_and_179"), ZERO)
            mine = by_id.get(b.id, {}).get("assets", [])
            income -= sum((r["total"] - r["section_179"] for r in mine), ZERO)
            if not b.assets:
                income -= b.expenses.depreciation_and_179
        for b in state.schedule_f:
            income += b.gross_income - sum((getattr(b.expenses, f) for f in type(b.expenses).model_fields
                                            if f != "depreciation_and_179"), ZERO)
            mine = by_id.get(b.id, {}).get("assets", [])
            income -= sum((r["total"] - r["section_179"] for r in mine), ZERO)
            if not b.assets:
                income -= b.expenses.depreciation_and_179
        elected = {key: sum((r["section_179"] for r in d["assets"]), ZERO) for key, d in by_id.items()}
        depreciation.limit_179(rows, income)
        room = max(ZERO, min(income, depreciation.dollar_limit(rows, state.tax_year))
                   - sum((r["section_179"] for r in rows), ZERO))
        for key, d in by_id.items():                 # earlier years' amounts, after this year's purchases
            d["business_income"] = max(ZERO, income)
            used = min(d["carryover_in"], room)
            room -= used
            d["carryover_used"] = used
            d["carried"] = elected[key] - sum((r["section_179"] for r in d["assets"]), ZERO) \
                + d["carryover_in"] - used
        for kind, x in owners:
            if x.id in by_id and by_id[x.id]["carried"]:
                warnings.append(f"'{x.name}': Section 179 of {by_id[x.id]['carried']:,.0f} is over the limit and "
                                f"carries to {state.tax_year + 1}. Enter it then as section_179_carryover.")

    for kind, x in owners:
        if x.id not in by_id:
            continue
        total = sum((r["total"] for r in by_id[x.id]["assets"]), ZERO) + by_id[x.id]["carryover_used"]
        field = "depreciation" if kind == "schedule_e" else "depreciation_and_179"
        typed = getattr(x.expenses, field)
        name = x.property_description if kind == "schedule_e" else x.name
        if not x.assets:                             # only a carryover: it adds to the typed figure
            total += typed
        elif typed and typed != total:
            warnings.append(f"'{name}': the {typed:,.0f} of depreciation you typed was replaced by {total:,.0f} "
                            "from the asset list. Put every asset on the list.")
        setattr(x.expenses, field, total)
        if kind != "schedule_e" and not x.assets:
            x.section_179_carryover = ZERO
        if kind == "schedule_e" and any(r["sold"] for r in by_id[x.id]["assets"]) and not disposed(x, state.tax_year):
            warnings.append(f"'{name}': part of the property was sold. Suspended passive losses stay until the whole "
                            "activity is sold.")
        if kind == "schedule_c" and x.vehicle.use_standard_mileage and x.vehicle.total_miles and any(
                a.category in depreciation.VEHICLES for a in x.assets):
            warnings.append(f"'{name}': the standard mileage rate already includes depreciation. Remove the vehicle "
                            "from the asset list, or use actual expenses.")
    return state, by_id, warnings
