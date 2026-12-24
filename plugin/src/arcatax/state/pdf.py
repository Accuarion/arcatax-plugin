"""Fill a state's own blank return form with the numbers from ``compute_state_return``.

A state is filled only if it has a field map in ``rules/<year>/state_forms/<xx>.json``. The map pins, by SHA-256, the
exact blank it was checked against: state forms rarely label their fields, so any other revision could put a number on
the wrong line, and is not filled at all. Only numbers are written. Name, SSN, address and signature stay blank.
Whether a filled form may be filed is decided by ``core.form_gate``, like every IRS form.

Map format: ``{"forms": [{"stem", "name", "url", "sha256", "note", "entries": [...]}]}``. An entry has ``line`` (the
printed line number), ``value`` (a line id of the state's rules file, or total_tax, withholding, estimated_payments,
total_payments, refund, amount_owed or subtraction) and one of ``field`` (one PDF field), ``boxes`` (one field per
digit, left to right, the last ``cents`` of them for cents) or, for a form with no fields, ``page`` (from 1), ``y`` and
``cells`` (the x centre of each printed box, in points).
"""

from __future__ import annotations

import hashlib
import json
import shutil
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ..core.form_gate import bundled_copy, readiness, stamp
from ..core.paths import _PACKAGE_DIR, _SOURCE_ROOT, ensure_private_dir, returns_dir, templates_dir
from ..core.pdf_filler import MAX_DOWNLOAD_BYTES, write_filled

TOTALS = ("total_tax", "withholding", "estimated_payments", "total_payments", "refund", "amount_owed")
BLANK_WHEN_ZERO = ("refund", "amount_owed", "estimated_payments", "subtraction")


def map_path(code: str, year: int) -> Path | None:
    rel = Path(str(year)) / "state_forms" / f"{code.lower()}.json"
    for base in (_SOURCE_ROOT / "rules", _PACKAGE_DIR / "_bundled_rules"):
        if (base / rel).exists():
            return base / rel
    return None


def form_map(code: str, year: int) -> list[dict[str, Any]]:
    path = map_path(code, year)
    return json.loads(path.read_text(encoding="utf-8"))["forms"] if path else []


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _download(url: str, sha256: str, dest: Path) -> None:
    """Fetch a blank from the state's own https address (only the URL is sent) and keep it only if it is the mapped one."""
    if urlsplit(url).scheme != "https":
        raise ValueError("Refusing to download a tax form over anything but https.")
    req = urllib.request.Request(url, headers={"User-Agent": "arcatax/0.1 (open-source local tax tool)"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (https, address from the shipped map)
        data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES or hashlib.sha256(data).hexdigest() != sha256:
        raise RuntimeError("The state now serves a different version of this form than ArcaTax was checked against, so "
                           "it was not filled. Update ArcaTax, or copy the numbers onto the form yourself.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)


def _blank(form: dict[str, Any], year: int, download: bool) -> Path | None:
    shipped = bundled_copy(form["stem"], year)
    if shipped is not None and _sha(shipped) == form["sha256"]:
        return shipped
    cached = templates_dir().parent / "state_blank" / f"{form['stem']}_{year}.pdf"
    if cached.exists() and _sha(cached) == form["sha256"]:
        return cached
    if not download:
        return None
    _download(form["url"], form["sha256"], cached)
    return cached


def field_values(entries: list[dict[str, Any]], values: dict[str, Any]) -> dict[str, str]:
    """{PDF field: text} for one form. Refuses rather than cut off a number or write two things into one field."""
    out: dict[str, str] = {}
    for entry in entries:
        key, line = entry["value"], entry["line"]
        if key not in values:
            raise RuntimeError(f"the field map is wrong (line {line} asks for unknown value '{key}').")
        amount = int(values[key])
        if key in BLANK_WHEN_ZERO and not amount:
            continue
        if "cells" in entry:
            continue  # printed, not a PDF field: see printed_digits
        if "field" in entry:
            cells = {entry["field"]: str(amount)}
        else:
            boxes = entry["boxes"]
            digits = str(amount) + "0" * entry.get("cents", 0)
            if amount < 0 or len(digits) > len(boxes):
                raise RuntimeError(f"line {line} has no room for {amount}.")
            cells = dict(zip(boxes, [""] * (len(boxes) - len(digits)) + list(digits)))
        for field, text in cells.items():
            # Some forms reuse a field name in two places. That is fine only while both show the same thing.
            if out.setdefault(field, text) != text:
                raise RuntimeError(f"the form uses one field for two amounts at line {line}; fill it by hand.")
    return out


def printed_digits(entries: list[dict[str, Any]], values: dict[str, Any]) -> dict[int, list[tuple[float, float, str]]]:
    """{page: [(x, y, character)]} for a form with no fields, right-aligned in its printed boxes."""
    out: dict[int, list[tuple[float, float, str]]] = {}
    for entry in entries:
        if "cells" not in entry:
            continue
        key, cells = entry["value"], entry["cells"]
        if key not in values:
            raise RuntimeError(f"the field map is wrong (line {entry['line']} asks for unknown value '{key}').")
        amount = int(values[key])
        if key in BLANK_WHEN_ZERO and not amount:
            continue
        text = str(amount)
        if len(text) > len(cells):
            raise RuntimeError(f"line {entry['line']} has no room for {amount}.")
        out.setdefault(entry["page"], []).extend(
            (x, entry["y"], ch) for x, ch in zip(cells[len(cells) - len(text):], text))
    return out


def _print_on(path: Path, pages: dict[int, list[tuple[float, float, str]]]) -> None:
    writer = PdfWriter(clone_from=PdfReader(str(path)))
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Courier-Bold")})
    for number, chars in pages.items():
        page = writer.pages[number - 1]
        overlay = PdfWriter().add_blank_page(width=float(page.mediabox.width), height=float(page.mediabox.height))
        overlay[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/ArcaNum"): font})})
        stream = DecodedStreamObject()
        # Courier is 0.6 em wide, so 12 pt text starts 3.6 pt left of the centre of its box
        stream.set_data("".join(f"BT /ArcaNum 12 Tf {x - 3.6:.1f} {y:.1f} Td ({ch}) Tj ET " for x, y, ch in chars)
                        .encode("ascii"))
        overlay[NameObject("/Contents")] = stream
        page.merge_page(overlay)
    with open(path, "wb") as fh:
        writer.write(fh)


def fill_state_return(result: dict[str, Any], year: int, download: bool = False) -> dict[str, Any]:
    """Write ``returns/<year>_<stem>_Draft.pdf`` for each mapped form of a computed state return. Forms that cannot be
    filled are listed with the reason; nothing is guessed."""
    code = result["state"]
    out: dict[str, Any] = {"state": code, "files": [], "not_filled": []}
    if not result.get("income_tax", True):
        return out
    forms = form_map(code, year)
    if not forms:
        out["not_filled"].append(f"ArcaTax cannot fill the {result['name']} form yet. Copy the numbers from "
                                 "calculate_state_return onto it.")
        return out
    values = {line["id"]: line["value"] for line in result["lines"]} | {k: result[k] for k in TOTALS}
    if "excl" in values:  # forms that show a subtraction with a minus sign
        values["subtraction"] = -values["excl"]
    for form in forms:
        try:
            blank = _blank(form, year, download)
            if blank is None:
                out["not_filled"].append(f"{form['name']}: no blank form on this computer. With your OK, export again "
                                         "with download_blank_form=true to get it from the state.")
                continue
            reader = PdfReader(str(blank))
            text = field_values(form["entries"], values)
            printed = printed_digits(form["entries"], values)
            missing = sorted(set(text) - set(reader.get_fields() or {}))
            if missing:
                raise RuntimeError(f"the field map is wrong (missing fields {missing}).")
            dest = returns_dir() / f"{year}_{form['stem']}_Draft.pdf"
            ensure_private_dir(dest.parent)
            if text:
                write_filled(reader, text, dest)
            else:
                shutil.copyfile(blank, dest)
                dest.chmod(0o600)
            if printed:
                _print_on(dest, printed)
            ready = readiness({form["stem"]: form["name"]}, year)
            if not ready["filing_ready"]:
                stamp(dest)
                out.setdefault("waiting_on", []).append(form["name"])
            out["files"].append(str(dest))
            if form.get("note"):
                out.setdefault("notes", []).append(f"{form['name']}: {form['note']}")
        except Exception as exc:  # one state form must not block the rest of the export
            out["not_filled"].append(f"{form['name']}: {type(exc).__name__}: {exc}")
    return out
