"""Depreciation from the asset lists on a business return: Form 1120-S line 14, Form 1065 line 16a, Form 8825 line 14."""
from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..core import depreciation
from .schema import BusinessReturnState

ZERO = Decimal(0)


def section_179(x: Any, detail: dict[str, Any], income: Decimal, year: int,
                warnings: list[str]) -> Decimal:
    """Schedule K line 11 (1120-S) or 12 (1065): this year's elections plus ``section_179_carryover``, held to the
    dollar limit and to the business's income before officer pay or guaranteed payments."""
    rows = detail.get("business", [])
    elected = sum((r["section_179"] for r in rows), ZERO) + x.section_179_carryover
    if not elected:
        return ZERO
    allowed = min(elected, depreciation.dollar_limit(rows, year), max(ZERO, income.quantize(Decimal(1))))
    if allowed < elected:
        warnings.append(f"Section 179 of {elected - allowed:,.0f} is over the business's limits and carries to "
                        f"{year + 1}. Enter it then as section_179_carryover on the business amounts.")
    return allowed


def for_form_4562(x: Any, detail: dict[str, Any], income: Decimal, allowed: Decimal) -> dict[str, Any]:
    """What Form 4562 needs for each activity with an asset list, keyed like ``detail``."""
    out = {}
    for name, rows in detail.items():
        own = name == "business"
        elected = sum((r["section_179"] for r in rows), ZERO)
        carry = x.section_179_carryover if own else ZERO
        out[name] = {"assets": rows, "business_income": max(ZERO, income), "carryover_in": carry,
                     "carryover_used": (allowed - elected) if own else ZERO,
                     "carried": (elected + carry - allowed) if own else ZERO}
    if x.section_179_carryover and "business" not in out:
        out["business"] = {"assets": [], "business_income": max(ZERO, income), "carryover_in": x.section_179_carryover,
                           "carryover_used": allowed, "carried": x.section_179_carryover - allowed}
    return out


def apply(state: BusinessReturnState) -> tuple[BusinessReturnState, dict[str, Any], list[str]]:
    """(a copy of ``state`` with the depreciation figures filled in, asset rows by activity, warnings).

    An activity with no assets keeps the figure the user typed. Section 179 is not on the depreciation line: it passes
    through to the owners (``section_179``). Rentals cannot elect it here."""
    def owners(s: BusinessReturnState) -> list[tuple[str, Any]]:
        inputs = [x for x in (s.inputs_1120s, s.inputs_1065) if x is not None]
        return [("business", x) for x in inputs] + [
            (p.nickname, p) for x in inputs for p in x.rental_properties]

    if not any(x.assets for _, x in owners(state)):
        return state, {}, []
    state = state.model_copy(deep=True)
    listed = owners(state)
    warnings: list[str] = []
    if any(a.section_179 for name, x in listed if name != "business" for a in x.assets):
        warnings.append("Section 179 on a rental property is not supported; it was left off.")
    flat = [a if name == "business" else a.model_copy(update={"section_179": ZERO})
            for name, x in listed for a in x.assets]
    rows, more = depreciation.compute(flat, state.tax_year)      # mid-quarter is tested across every activity
    warnings += more
    detail, i = {}, 0
    for name, x in listed:
        if not x.assets:
            continue
        mine = rows[i:i + len(x.assets)]
        i += len(x.assets)
        total = sum((r["total"] - r["section_179"] for r in mine), ZERO)
        if x.depreciation and x.depreciation != total:
            warnings.append(f"'{name}': the {x.depreciation:,.0f} of depreciation you typed was replaced by "
                            f"{total:,.0f} from the asset list. Put every asset on the list.")
        x.depreciation = total
        detail[name] = mine
    return state, detail, warnings
