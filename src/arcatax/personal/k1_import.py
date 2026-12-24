"""Bring a K-1 finished on the business side into the personal return: list, stage, then save once the user confirms."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from ..core.k1_handoff import K1Handoff, newest_by_record, read_handoffs
from . import intake
from .schema import Owner, ScheduleK1_1065, ScheduleK1_1120S, TaxReturnState

# K-1 box -> field of ScheduleK1_1120S. Every box not listed here is shown to the user as "cannot import".
BOX_FIELDS = {
    "11": "box11_section_179", "6": "box6_royalties",
    "1": "box1_ordinary_business_income", "2": "box2_net_rental_real_estate", "3": "box3_other_net_rental",
    "4": "box4_interest", "5a": "box5a_ordinary_dividends", "5b": "box5b_qualified_dividends",
    "7": "box7_net_short_term_gain", "8a": "box8a_net_long_term_gain", "16C": "box16c_nondeductible",
    "16D": "box16d_distributions",
}
NOT_IMPORTED = {
    "17A": "Investment income: only matters for Form 4952 (investment interest), which ArcaTax does not prepare.",
}
PARTNER_BOX_FIELDS = {
    "1": "box1_ordinary_business_income", "2": "box2_net_rental_real_estate", "3": "box3_other_net_rental",
    "12": "box12_section_179", "7": "box7_royalties",
    "4a": "box4a_guaranteed_services", "4b": "box4b_guaranteed_capital", "5": "box5_interest",
    "6a": "box6a_ordinary_dividends", "6b": "box6b_qualified_dividends", "8": "box8_net_short_term_gain",
    "9a": "box9a_net_long_term_gain", "13A": "box13a_cash_contributions", "14A": "box14a_self_employment",
    "18C": "box18c_nondeductible", "19A": "box19a_distributions",
}
PARTNER_NOT_IMPORTED = {
    "20A": NOT_IMPORTED["17A"],
}


def _collection(h: K1Handoff) -> str:
    return "k1_1065" if h.form == "1065" else "k1_1120s"


def _split(h: K1Handoff) -> tuple[dict[str, Decimal], list[dict[str, Any]]]:
    fields, not_imported = ((PARTNER_BOX_FIELDS, PARTNER_NOT_IMPORTED) if h.form == "1065" else (BOX_FIELDS, NOT_IMPORTED))
    unknown = set(h.boxes) - set(fields) - set(not_imported) - ({"4c"} if h.form == "1065" else set())   # 4c = 4a + 4b
    if unknown:
        raise ValueError(f"unknown K-1 boxes {sorted(unknown)}")
    taken = {fields[b]: v for b, v in h.boxes.items() if b in fields}
    left = [{"box": b, "amount": h.boxes[b], "why": why} for b, why in not_imported.items() if h.boxes.get(b)]
    return taken, left


def summary(h: K1Handoff) -> dict[str, Any]:
    return {"handoff_id": h.handoff_id, "form": h.form, "business": h.entity_nickname, "owner": h.shareholder_nickname,
            "finalized_at": h.finalized_at}


def staleness(state: TaxReturnState) -> list[str]:
    """One message per imported K-1 whose business return was finalized again with different amounts or inputs."""
    if not state.k1_imports:
        return []
    newest = newest_by_record(state.tax_year)
    saved = {k.id: k for k in (*state.k1_1120s, *state.k1_1065)}
    return [f"[K-1 '{saved[rid].label}'] This K-1 changed on the business side after you imported it. Import the new "
            "version? (Nothing changes until you confirm.)"
            for rid, handoff_id in state.k1_imports.items()
            if rid in saved and rid in newest and newest[rid].handoff_id != handoff_id]


def stage(handoff_id: str, tax_year: int) -> dict[str, Any]:
    h = next((x for x in read_handoffs(tax_year) if x.handoff_id == handoff_id), None)
    if h is None:
        return {"ok": False, "status": "error", "message": "No K-1 with that id. Call list_k1_handoffs."}
    if newest_by_record(tax_year)[h.record_id].handoff_id != handoff_id:
        return {"ok": False, "status": "error", "message": "A newer version of this K-1 exists. Use that one."}
    taken, left = _split(h)
    intake.save_pending(handoff_id, {"kind": "k1_handoff", "handoff": h.model_dump(mode="json")})
    if h.partner:
        taken = {**taken, **h.partner.model_dump()}
    ask = ("what their basis in the partnership was at the start of the year, including their share of its debts (not the item L "
           "capital account), and, if there is rental income, whether they actively participate" if h.partner else
           "what their stock basis was at the start of the year")
    return {"ok": True, "status": "not_saved_yet", **summary(h), "will_be_imported": taken,
            "section_199a": {**h.section_199a, "is_sstb": h.is_sstb}, "cannot_be_imported": left,
            "next_step": "Show every amount to the user. Ask whether they materially participate in the business and "
                         f"{ask}. Then call confirm_k1_handoff."}


def confirm(state: TaxReturnState, handoff_id: str, materially_participates: bool, owner: Owner,
            basis: Decimal | None, replace_record_id: str | None, rental_active: bool | None = None) -> dict[str, Any]:
    """Add the staged K-1 to ``state``. The caller saves the state and then clears the pending copy."""
    pend = intake.load_pending(handoff_id)
    if not pend or pend.get("kind") != "k1_handoff":
        return {"ok": False, "status": "error", "message": "That K-1 is not staged. Call stage_k1_handoff first."}
    h = K1Handoff.model_validate(pend["handoff"])
    if h.tax_year != state.tax_year:
        return {"ok": False, "status": "error", "message": "That K-1 is for a different tax year."}
    basis_field = "basis_start_of_year" if h.partner else "stock_basis_start_of_year"
    old = {k.id: k for k in getattr(state, _collection(h))}
    if replace_record_id is not None and (replace_record_id not in old or replace_record_id in state.k1_imports):
        return {"ok": False, "status": "error", "message": "replace_record_id must be a K-1 that was typed by hand."}
    nick = h.entity_nickname.casefold()
    twins = [k for k in old.values() if k.id not in (h.record_id, replace_record_id) and k.id not in state.k1_imports
             and k.entity_nickname.strip().casefold() == nick and k.owner == owner]
    if twins and h.record_id not in old:
        return {"ok": False, "status": "needs_answer", "existing_record_id": twins[0].id,
                "question": f"A K-1 for '{twins[0].label}' was already typed in by hand. Adding this one would count "
                            "the income twice. Replace the typed one? If yes, pass its id as replace_record_id."}
    previous = old.get(h.record_id) or old.get(replace_record_id or "")
    if basis is None and previous is not None:
        basis = getattr(previous, basis_field)
    taken, left = _split(h)
    q = h.section_199a
    common = {"id": h.record_id, "owner": owner, "entity_nickname": h.entity_nickname,
              "material_participation": materially_participates, basis_field: basis, "qbi_override": q["qbi"],
              "qbi_from_rentals": q["qbi_from_rentals"], "w2_wages": q["w2_wages"], "ubia": q["ubia"], "is_sstb": h.is_sstb}
    k1: ScheduleK1_1065 | ScheduleK1_1120S
    if h.partner:
        if rental_active is None and isinstance(previous, ScheduleK1_1065):
            rental_active = previous.rental_active_participation
        if h.partner.limited_partner and rental_active:
            return {"ok": False, "status": "error", "message": "A limited partner does not count as actively participating in "
                                                               "a rental."}
        k1 = ScheduleK1_1065(rental_active_participation=bool(rental_active), **common, **taken, **h.partner.model_dump())
    else:
        k1 = ScheduleK1_1120S(ownership_pct=h.item_g_allocation_pct, **common, **taken)
    if replace_record_id:
        state.remove(replace_record_id)
    replaced = state.upsert(_collection(h), k1)
    state.k1_imports[h.record_id] = h.handoff_id
    return {"ok": True, "record_id": h.record_id, "replaced_existing": replaced or bool(replace_record_id),
            "not_imported": left}
