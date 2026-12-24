"""Fill the official 2026 Form 1120-S or Form 1065 and one Schedule K-1 per owner (Form 1065 values: ``pdf_1065``).

Numbers only: names, EINs, SSNs, addresses, dates and signatures stay blank, because ArcaTax never stores them.
Every figure comes from the return engines. Nothing is filled unless the blank form is for the right year and every field
used still carries the description recorded in ``rules/<year>/business/pdf_fields_<form>.json``, so a form the IRS has
rearranged is refused rather than filled on the wrong lines.
"""

from __future__ import annotations

import json
import re
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from ..core.form_gate import is_tested
from ..core.paths import business_returns_dir, business_rules_path, ensure_private_dir, templates_dir
from ..core.pdf_filler import MAX_DOWNLOAD_BYTES, FormNotAvailable, FormYearMismatch, field_descriptions, write_filled
from . import pdf_4562, pdf_attachments
from .schema import AccountingMethod, BusinessReturnState

FORMS = {
    "1120s": ("Form 1120-S", "https://www.irs.gov/pub/irs-pdf/f1120s.pdf", r"Form\s*1120-S\s*(\d{4})(?!\d)"),
    "1120s_k1": ("Schedule K-1 (Form 1120-S)", "https://www.irs.gov/pub/irs-pdf/f1120ssk.pdf",
                 r"Schedule K-1\s*\(Form 1120-S\)\s*(\d{4})(?!\d)"),
    "1065": ("Form 1065", "https://www.irs.gov/pub/irs-pdf/f1065.pdf", r"Form\s*1065\s*\(?(\d{4})(?!\d)"),
    "1065_k1": ("Schedule K-1 (Form 1065)", "https://www.irs.gov/pub/irs-pdf/f1065sk1.pdf",
                r"Schedule K-1\s*\(Form 1065\)\s*(\d{4})(?!\d)"),
}
STEMS = {form: url.rsplit("/", 1)[-1].removesuffix(".pdf") for form, (_, url, _) in FORMS.items()}


def needed_forms(s: BusinessReturnState, r: dict[str, Any]) -> dict[str, str]:
    """{irs.gov file stem: form name} for every form this business return needs (core/form_gate.py)."""
    form = "1065" if r.get("form") == "1065" else "1120s"
    need = {STEMS[f]: FORMS[f][0] for f in (form, f"{form}_k1")}
    if r.get("form_1125a"):
        need["f1125a"] = "Form 1125-A"
    if r.get("form_1125e_required"):
        need["f1125e"] = "Form 1125-E"
    if r.get("form_8825"):
        need["f8825"] = "Form 8825"
    if r.get("schedule_d"):
        need["f1065sd" if form == "1065" else "f1120ssd"] = f"Schedule D (Form {r['form']})"
        if r["schedule_d"].get("form_8949"):
            need["f8949"] = "Form 8949"
    if r.get("schedule_b1"):
        need["f1065sb1"] = "Schedule B-1"
    rentals = (r.get("form_8825") or {}).get("properties", [])
    if r.get("depreciation") or r["page1"].get("16a" if form == "1065" else "14") or any(p["lines"].get("14") for p in rentals):
        need["f4562"] = "Form 4562"
    return need


# Shown even when zero; every other zero line is left blank.
ALWAYS = {"p1": {"1a", "1c", "3", "6", "21", "22"}, "k": {"1", "18"}, "l": {"15", "27"}, "m1": {"1", "4", "7", "8"},
          "m2a": {"1", "6", "8"}}
NETS = {"2b": "2a", "10b": "10a", "11b": "11a", "13b": "13a"}   # Schedule L: cost less allowance, in columns (b) and (d)


class FormLayoutError(RuntimeError):
    """The blank form's fields are not the ones ArcaTax checked, or a figure has no place on the form."""


def blank_path(form: str, year: int) -> Path:
    return templates_dir() / f"f{form}_{year}.pdf"


def printed_year(form: str, pdf: Path) -> int | None:
    try:
        m = re.search(FORMS[form][2], PdfReader(str(pdf)).pages[0].extract_text() or "")
    except Exception:   # damaged or not a PDF
        return None
    return int(m.group(1)) if m else None


def blank_form(form: str, year: int, download: bool = False) -> Path:
    """The user's blank form for this year, or, only when explicitly allowed, a one-time download from irs.gov."""
    name, url, _ = FORMS[form]
    dest = blank_path(form, year)
    if dest.exists() and printed_year(form, dest) == year:
        return dest
    if not download:
        raise FormNotAvailable(f"The blank {year} {name} is not on this computer yet. ArcaTax can download it from "
                               "irs.gov if the user agrees (no tax data is sent).")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "arcatax/0.1 (open-source local tax tool)"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (fixed https irs.gov address)
        data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES or not data.startswith(b"%PDF"):
        raise RuntimeError("irs.gov did not return the form (unexpected file). Nothing was saved.")
    tmp = dest.with_suffix(".pdf.part")
    tmp.write_bytes(data)
    if printed_year(form, tmp) != year:
        tmp.unlink()
        raise FormYearMismatch(f"irs.gov did not return the {year} {name}. Nothing was saved or filled.")
    tmp.replace(dest)
    return dest


def _whole(v: Any) -> str:
    d = Decimal(str(v))
    if d != d.to_integral_value():
        raise FormLayoutError("A figure is not in whole dollars.")
    return str(int(d))


def _plain(v: Any) -> str:
    d = Decimal(str(v))
    return str(int(d)) if d == d.to_integral_value() else str(d.normalize())


def form_values(s: BusinessReturnState, r: dict[str, Any]) -> dict[str, str]:
    """{key in the field map: text} for Form 1120-S."""
    out: dict[str, str] = {}

    def put(group: str, lines: dict[str, Any]) -> None:
        for line, v in lines.items():
            if v or line in ALWAYS.get(group, ()):
                out[f"{group}.{line}"] = _whole(v)

    if s.profile.total_assets_end_of_year is not None:
        out["p1.F"] = _whole(s.profile.total_assets_end_of_year)
    out["p1.I"] = str(r["shareholders_during_year"])
    put("p1", r["page1"])
    put("k", r["schedule_k"])
    if s.profile.accounting_method in (AccountingMethod.CASH, AccountingMethod.ACCRUAL):   # "Other" needs words
        out[f"b1.{s.profile.accounting_method.value}"] = "x"
    q11 = r["schedule_b"]["q11_answer_yes"]
    if q11 is not None:
        out["b11.yes" if q11 else "b11.no"] = "x"
    if r["schedule_l"]:
        for when, inner, outer in (("beginning", "a", "b"), ("end", "c", "d")):
            col = r["schedule_l"][when]
            for line, v in col.items():
                if not v and line not in ALWAYS["l"]:
                    continue
                gross = line in NETS or line in NETS.values()
                out[f"l.{line}.{inner if gross else outer}"] = _whole(v)
            for contra, cost in NETS.items():
                if col[contra] or col[cost]:
                    out[f"l.{contra}.{outer}"] = _whole(col[cost] - col[contra])
    if r["schedule_m1"]:
        m = dict(r["schedule_m1"])
        m["3"], m["5"], m["6"] = m["3a"] + m["3b"], m["5a"], m["6a"]   # the amount columns
        put("m1", m)
    put("m2a", r["schedule_m2"]["a"])
    put("m2d", r["schedule_m2"]["d"])
    return out


def k1_values(k1: dict[str, Any]) -> dict[str, str]:
    """{key in the field map: text} for one Schedule K-1."""
    out = {"D.beginning": _plain(k1["item_d_total_shares"]["beginning"]), "D.end": _plain(k1["item_d_total_shares"]["end"]),
           "G": str(k1["item_g_allocation_pct"]),
           "H.beginning": _plain(k1["item_h_shares"]["beginning"]), "H.end": _plain(k1["item_h_shares"]["end"])}
    coded: dict[str, list[tuple[str, str]]] = {"16": [], "17": []}
    for box, v in k1["boxes"].items():
        if box == "17V":
            coded["17"].append(("V*", "STMT"))                 # the figures go on the attached statement
        elif v and box[:2] in coded:
            coded[box[:2]].append((box[2:], _whole(v)))
        elif v or box == "1":
            out[f"box.{box}"] = _whole(v)
    for box, items in coded.items():
        for i, (code, amount) in enumerate(items, 1):
            out[f"box.{box}.{i}.code"], out[f"box.{box}.{i}.amount"] = code, amount
    return out


def field_map(year: int) -> dict[str, dict[str, dict[str, str]]]:
    folder = business_rules_path(year, "form_1120s").parent
    return {form: fields for name in ("1120s", "1065")
            for form, fields in json.loads((folder / f"pdf_fields_{name}.json").read_text(encoding="utf-8"))["forms"].items()}


def _fill(form: str, year: int, template: Path, values: dict[str, str], out_path: Path) -> None:
    if printed_year(form, template) != year:
        raise FormYearMismatch(f"The blank {FORMS[form][0]} is not the {year} form. Nothing was filled.")
    fmap = field_map(year)[form]
    reader = PdfReader(str(template))
    fields = reader.get_fields() or {}
    found = field_descriptions(reader, fields)
    no_place = sorted(set(values) - set(fmap))
    if no_place:
        raise FormLayoutError(f"These figures have no place on ArcaTax's {FORMS[form][0]} map: {', '.join(no_place)}. "
                              "Nothing was filled; use the filing guide.")
    texts: dict[str, str] = {}
    for key, v in values.items():
        f = fmap[key]
        if f["field"] not in fields or found[f["field"]] != f["description"]:
            raise FormLayoutError(f"The IRS changed this {FORMS[form][0]} since ArcaTax checked it ({key}). Nothing was "
                                  "filled; use the filing guide and look for an ArcaTax update.")
        texts[f["field"]] = f.get("check", v)
    write_filled(reader, texts, out_path)


def attachments(r: dict[str, Any]) -> list[str]:
    """What must go with the PDFs; ArcaTax gives the figures in the filing guide but does not fill these."""
    out = ["A section 199A statement for each Schedule K-1 (box 17, code V)"]
    if r["line20_statement"]:
        out.append("The line 20 statement (other deductions)")
    if r["form_1125e_required"]:
        out.append("Form 1125-E (compensation of officers)")
    return out + attachments_common(r, r["page1"]["14"], ("6", "9", "14", "18", "21", "25"))


def attachments_common(r: dict[str, Any], depreciation: Any, statement_lines: tuple[str, ...]) -> list[str]:
    out = []                      # Forms 1125-A and 8825 and Schedule D are filled by add_attachments
    if r.get("form_8825"):
        out.append("The property addresses on Form 8825 line 1, and Schedule A (Form 8825) for other deductions")
    if depreciation or (r.get("form_8825") and any(p["lines"].get("14") for p in r["form_8825"]["properties"])):
        out.append("Form 4562 (depreciation), when its instructions require it")
    if r["schedule_l"] and any(r["schedule_l"][w][n] for w in ("beginning", "end") for n in statement_lines):
        out.append("Statements for the Schedule L lines marked 'attach statement'")
    return out


def fill_1120s_forms(s: BusinessReturnState, r: dict[str, Any], download: bool = False) -> dict[str, Any]:
    out = write_forms(s, "1120s", form_values(s, r), [(k["shareholder_id"], k["nickname"], k1_values(k)) for k in r["k1s"]],
                      download)
    return {**add_attachments(s, r, add_4562(s, r, out, download), download), "still_to_attach": attachments(r),
            "left_blank": ["Names, EIN, SSNs, addresses, dates, bank details and signatures",
                           "Form 1120-S items A, B, D, E, G, H and J, and every Schedule B question except 1 and 11",
                           "Schedule K-1 items A to C, E, F and I, and all its checkboxes"]}


def add_attachments(s: BusinessReturnState, r: dict[str, Any], out: dict[str, Any], download: bool) -> dict[str, Any]:
    """Forms 1125-A and 8825, Schedule D and Form 8949 next to the return."""
    made = pdf_attachments.fill(s, r, ensure_private_dir(ensure_private_dir(business_returns_dir()) / s.entity_id),
                                download)
    out["files"] += [{"file": f"business_returns/{s.entity_id}/{p.name}", "form": name} for p, name in made["files"]]
    out["untested"] = out["untested"] + made["untested"]
    if made["not_filled"]:
        out["not_filled"] = out.get("not_filled", []) + made["not_filled"]
    return out


def add_4562(s: BusinessReturnState, r: dict[str, Any], out: dict[str, Any], download: bool) -> dict[str, Any]:
    """Form 4562 next to the return, for activities with an asset list."""
    made = pdf_4562.fill(s, r, ensure_private_dir(ensure_private_dir(business_returns_dir()) / s.entity_id), download)
    out["files"] += [{"file": f"business_returns/{s.entity_id}/{p.name}", "form": "Form 4562"} for p in made["files"]]
    out["untested"] = out["untested"] + made["untested"]
    if made["not_filled"]:
        out["not_filled"] = made["not_filled"]
    return out


def write_forms(s: BusinessReturnState, form: str, main: dict[str, str], k1s: list[tuple[str, str, dict[str, str]]],
                download: bool) -> dict[str, Any]:
    """Write the return and every K-1 (owner id, nickname, values) into ``business_returns/<entity id>/``. All blanks are
    found first, so a missing form leaves nothing half done."""
    year = s.tax_year
    blanks = {f: blank_form(f, year, download) for f in (form, f"{form}_k1")}
    folder = ensure_private_dir(ensure_private_dir(business_returns_dir()) / s.entity_id)
    jobs = [(form, main, folder / f"{year}_Form{form.upper()}_Draft.pdf", "")]
    jobs += [(f"{form}_k1", values, folder / f"{year}_K1_{owner}_Draft.pdf", nickname) for owner, nickname, values in k1s]
    written: list[tuple[Path, Path]] = []
    try:
        for f, values, dest, _ in jobs:
            part = dest.with_suffix(".pdf.part")
            written.append((part, dest))
            _fill(f, year, blanks[f], values, part)
    except Exception:
        for part, _ in written:
            part.unlink(missing_ok=True)
        raise
    for part, dest in written:
        part.replace(dest)
    made = {dest.name for _, dest in written}
    old = sorted(p.name for p in folder.glob(f"{year}_K1_*_Draft.pdf") if p.name not in made)
    untested = [FORMS[f][0] for f, path in blanks.items() if not is_tested(path, STEMS[f], year)]
    out: dict[str, Any] = {"untested": untested, "files": [{"file": f"business_returns/{s.entity_id}/{dest.name}",
                                      "form": FORMS[f][0] + (f" for '{who}'" if who else "")} for f, _, dest, who in jobs]}
    if old:
        out["old_k1_files"] = {"files": old, "note": "From an earlier run, for owners no longer on file. Do not use them."}
    return out
