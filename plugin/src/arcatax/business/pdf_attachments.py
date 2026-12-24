"""Forms 1125-A and 8825, Schedule D and Form 8949 for a partnership or S corporation.

Addresses, names, EINs and the checkboxes about inventory methods other than the valuation stay blank."""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from ..core.form_gate import is_tested
from ..personal import schedule_pdfs as sp
from .schema import BusinessReturnState

ZERO = Decimal(0)


def _whole(v: Any) -> Decimal:
    return Decimal(v).quantize(Decimal(1), rounding=ROUND_HALF_UP)


def _cells(values: dict[str, Any]) -> dict[str, Any]:
    return {k: (v if isinstance(v, str) else _whole(v)) for k, v in values.items() if v}


def sheets(s: BusinessReturnState, r: dict[str, Any]) -> list[sp.Schedule]:
    out: list[sp.Schedule] = []
    fa = r.get("form_1125a")
    if fa:
        lines = _cells(fa["lines"])
        lines["9a_cost" if fa["line_9"]["9a"] == "cost" else "9a_lcm"] = "/Yes"
        out.append(sp.Schedule("form_1125a", lines))
    f8825 = r.get("form_8825")
    if f8825:
        lines = {}
        props = f8825["properties"]
        for letter, p in zip("ABCD", props):
            lines |= _cells({f"1b_{letter}": str(p["type_code"]), f"1d_{letter}": str(p["fair_rental_days"]),
                             f"1e_{letter}": str(p["personal_use_days"] or "")})
            lines |= _cells({f"{n}_{letter}": v for n, v in p["lines"].items() if n not in ("15", "16")})
        lines |= _cells({k: f8825[k] for k in ("20a", "20b", "21", "22a", "23")})
        out.append(sp.Schedule("form_8825", lines, skip="" if len(props) <= 4 else
                               "There are more than four rental properties. Use the filing guide for page 2."))
    sd = r.get("schedule_d")
    if sd:
        partnership = r.get("form") == "1065"
        lines = _cells({f"{n}_{c}": v for n, cells in sd["lines"].items() for c, v in cells.items()
                        if not (c == "g" and n in ("1a", "8a"))})
        dist = "14" if partnership else "13"
        lines |= _cells({"7": sd["7"], dist: sd[dist], "15": sd["15"]})
        if not partnership and sd.get("part_iii_23"):
            lines["23"] = _whole(sd["part_iii_23"])
        out.append(sp.Schedule("schedule_d_1065" if partnership else "schedule_d_1120s", lines))
        out += _forms_8949(sd)
    return out


def _forms_8949(sd: dict[str, Any]) -> list[sp.Schedule]:
    """One copy holds a page of short-term rows (one box) and a page of long-term rows (one box)."""
    pages: dict[str, list[tuple[str, list[dict[str, Any]]]]] = {"short": [], "long": []}
    for term, letters in sp.BOXES.items():
        for box in letters:
            rows = sd.get("form_8949", {}).get(box, {}).get("rows", [])
            pages[term] += [(box, rows[i:i + sp.ROWS_8949]) for i in range(0, len(rows), sp.ROWS_8949)]
    copies = max(len(pages["short"]), len(pages["long"]))
    out = []
    for n in range(copies):
        lines: dict[str, Any] = {}
        for page, term in ((1, "short"), (2, "long")):
            if n >= len(pages[term]):
                continue
            box, rows = pages[term][n]
            lines[f"box_{box}"] = f"/{sp.BOXES[term].index(box) + 1}"
            for i, row in enumerate(rows, 1):
                day = [f"{y}" for y in (row["date_acquired"], row["date_sold"])]
                day = [f"{d[5:7]}/{d[8:10]}/{d[:4]}" for d in day]
                cells = {"a": row["description"], "b": day[0], "c": day[1], "d": row["d"], "e": row["e"],
                         "f": row["f"] or "", "g": row["g"], "h": row["h"]}
                lines |= {f"{page}_{k}_{i}": v for k, v in _cells(cells).items()}
            lines |= _cells({f"{page}_total_{c}": sum((row[c] or ZERO for row in rows), ZERO) for c in "degh"})
        out.append(sp.Schedule("form_8949", lines, suffix=f"_{n + 1}" if copies > 1 else ""))
    return out


def fill(s: BusinessReturnState, r: dict[str, Any], folder: Path, download: bool) -> dict[str, Any]:
    out: dict[str, Any] = {"files": [], "untested": [], "not_filled": []}
    year = s.tax_year
    for form in ("form_1125a", "form_8825", "schedule_d_1120s", "schedule_d_1065", "form_8949"):
        for old in folder.glob(f"{year}_{sp.FORMS[form][0].replace(' ', '')}*.pdf"):
            old.unlink()
    for sheet in sheets(s, r):
        name, stem = sp.FORMS[sheet.form][0], sp.FORMS[sheet.form][1]
        reason = sheet.skip
        if not reason:
            blank = sp._blank(sheet.form, year, download)
            if isinstance(blank, str):
                reason = blank
            else:
                draft = blank.name.endswith("_draft.pdf")
                dest = folder / (f"{year}_{name.replace(' ', '')}{sheet.suffix}_"
                                 f"{'IRS_DRAFT_NOT_FOR_FILING' if draft else 'Draft'}.pdf")
                reason = sp._write(blank, sp.field_map(year)[sheet.form], sheet.lines, dest)
                if not reason:
                    out["files"].append((dest, name))
                    if draft or not is_tested(blank, stem, year):
                        out["untested"].append(name)
        if reason:
            out["not_filled"].append({"form": name, "reason": reason})
    return out
