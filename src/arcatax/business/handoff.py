"""Freeze one owner's K-1 so the personal return can import it (the file format is core/k1_handoff.py)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .. import __version__
from ..core.k1_handoff import K1Handoff, PartnerItems, fingerprint, write_handoff
from ..core.paths import business_rules_path
from .engine_1120s import NeedsAnswer, OutOfScope
from .schema import BusinessReturnState, Liabilities, PartnerClass


def return_fingerprint(s: BusinessReturnState) -> str:
    """Changes whenever an input of the business return changes; ignores when it was saved and the e-file counts."""
    return fingerprint(s.model_dump(mode="json", exclude={"updated_at", "efile_screen"}))


def finalize(s: BusinessReturnState, result: dict[str, Any], owner_id: str) -> K1Handoff:
    """``owner_id`` is a shareholder (Form 1120-S) or a partner (Form 1065)."""
    partnership = result["form"] == "1065"
    k1 = next((k for k in result["k1s"] if k["partner_id" if partnership else "shareholder_id"] == owner_id), None)
    if k1 is None:
        raise KeyError(owner_id)
    if not result["page1_lines_2_3_final"]:
        raise OutOfScope("This K-1 is not final yet: first answer whether the business sells products or holds "
                         "inventory.")
    rules_fp = fingerprint(business_rules_path(s.tax_year, "form_1065" if partnership else "form_1120s").read_bytes())
    inputs_fp = return_fingerprint(s)
    version = fingerprint(inputs_fp + rules_fp + __version__)[:12]
    record_id = f"k1s-{s.entity_id}-{owner_id}"
    code = "20Z" if partnership else "17V"
    v = k1["boxes"][code]
    extra: dict[str, Any] = {}
    if partnership:
        p = next(p for p in s.partners if p.id == owner_id)
        if p.liabilities_beginning is None or p.liabilities_end is None:
            raise NeedsAnswer(f"What was the share of '{p.nickname}' in the partnership's debts at the start and at the end of the "
                              "year (item K1; zero if none)? It changes how much loss the partner can deduct.")

        def total(d: Liabilities) -> Any:
            return d.nonrecourse + d.qualified_nonrecourse + d.recourse
        extra["partner"] = PartnerItems(
            limited_partner=p.partner_class == PartnerClass.LIMITED_OR_OTHER_MEMBER, cash_contributed=p.cash_contributed,
            liabilities_beginning=total(p.liabilities_beginning), liabilities_end=total(p.liabilities_end),
            nonrecourse_end=p.liabilities_end.nonrecourse)
    else:
        extra.update(item_g_allocation_pct=k1["item_g_allocation_pct"], item_h_shares=k1["item_h_shares"])
    h = K1Handoff(
        handoff_id=f"{record_id}-{version}", record_id=record_id, form=result["form"], tax_year=s.tax_year,
        entity_nickname=s.profile.nickname, shareholder_nickname=k1["nickname"],
        boxes={n: a for n, a in k1["boxes"].items() if n != code},
        section_199a={n: v[n] for n in ("qbi", "qbi_from_rentals", "w2_wages", "ubia")}, is_sstb=v["sstb"],
        arcatax_version=__version__, rules_fingerprint=rules_fp, return_fingerprint=inputs_fp,
        finalized_at=datetime.now(timezone.utc).isoformat(timespec="microseconds"), **extra)
    write_handoff(h)
    return h
