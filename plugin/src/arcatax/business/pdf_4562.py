"""Form 4562 for a partnership or S corporation: one for the business and one for each rental with an asset list.

The blank, its field map and the line layout are the ones Schedule C uses."""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

from ..core import depreciation
from ..core.form_gate import is_tested
from ..personal import schedule_pdfs as sp
from .schema import BusinessReturnState

ZERO = Decimal(0)


def fill(s: BusinessReturnState, r: dict[str, Any], folder: Path, download: bool) -> dict[str, Any]:
    """Written into ``folder``. ``untested`` and ``irs_draft`` say which forms came from a blank that is not final."""
    detail = r.get("depreciation") or {}
    out: dict[str, Any] = {"files": [], "untested": [], "not_filled": []}
    year = s.tax_year
    for old in folder.glob(f"{year}_Form4562*.pdf"):
        old.unlink()
    if not detail:
        return out
    inputs = s.inputs_1065 if r.get("form") == "1065" else s.inputs_1120s
    limits = depreciation.rules(year)["section_179"]
    rentals = {p.nickname: (n, p) for n, p in enumerate(inputs.rental_properties, 1)}
    with_179 = sum(bool(d["carryover_in"]) or any(a["elected_179"] for a in d["assets"]) for d in detail.values())
    for name, info in detail.items():
        if name == "business":
            label, suffix = f"Form {r['form']}", ""
            total = r["page1"]["16a" if r.get("form") == "1065" else "14"]
        else:
            n = rentals[name][0]
            label, total, suffix = f"Form 8825 rental {n}", r["form_8825"]["properties"][n - 1]["lines"]["14"], f"_rental{n}"
        sheet = sp._form_4562(info, limits, label, total, with_179, pass_through=True)
        reason = sheet.skip
        if not reason:
            blank = sp._blank("form_4562", year, download)
            if isinstance(blank, str):
                reason = blank
            else:
                draft = blank.name.endswith("_draft.pdf")
                dest = folder / f"{year}_Form4562{suffix}_{'IRS_DRAFT_NOT_FOR_FILING' if draft else 'Draft'}.pdf"
                reason = sp._write(blank, sp.field_map(year)["form_4562"], sheet.lines, dest)
                if not reason:
                    out["files"].append(dest)
                    if draft or not is_tested(blank, "f4562", year):
                        out["untested"] = ["Form 4562"]
        if reason:
            out["not_filled"].append({"form": f"Form 4562 ({label})", "reason": reason})
    return out
