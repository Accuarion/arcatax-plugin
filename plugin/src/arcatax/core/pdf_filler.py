"""Fill the official IRS Form 1040 PDF from a calculated ``Form1040Result``.

Only the *numbers* are filled. Name, SSN, address and signature are left blank on
purpose: ArcaTax never stores them, so type them in yourself before filing.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import sys
import urllib.request
from decimal import Decimal
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter

from .. import SUPPORTED_TAX_YEAR
from .form_gate import FormIntegrityError, bundled_copy, is_tested  # noqa: F401 (FormIntegrityError is re-exported)
from .paths import ensure_private_dir, field_map_path, returns_dir, templates_dir

IRS_F1040_URL = "https://www.irs.gov/pub/irs-pdf/f1040.pdf"
MAX_DOWNLOAD_BYTES = 10 * 1024 * 1024


def blank_form_path(year: int = SUPPORTED_TAX_YEAR) -> Path:
    """Where a downloaded blank form is kept: one file per tax year."""
    return templates_dir() / f"f1040_{year}.pdf"


def form_year(pdf: Path) -> int | None:
    """The tax year printed on a blank Form 1040's first page, or None if it can't be read or isn't a Form 1040."""
    try:
        m = re.search(r"Form\s*1040\s*(\d{4})(?!\d)", PdfReader(str(pdf)).pages[0].extract_text() or "")
    except Exception:  # damaged or non-PDF file
        return None
    return int(m.group(1)) if m else None


def ensure_blank_form(dest: Path | None = None, url: str = IRS_F1040_URL, force: bool = False,
                      year: int = SUPPORTED_TAX_YEAR) -> Path:
    """Download the blank IRS Form 1040 for ``year`` unless it is already here. Only irs.gov is used, and a form for
    another year is never kept."""
    dest = dest or blank_form_path(year)
    if dest.exists() and not force and form_year(dest) == year:
        return dest
    if not url.startswith("https://www.irs.gov/"):
        raise ValueError("Refusing to download a tax form from a non-irs.gov URL.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "arcatax/0.1 (open-source local tax tool)"})
    with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (https, irs.gov only)
        data = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(data) > MAX_DOWNLOAD_BYTES:
        raise RuntimeError("Downloaded file is larger than expected; aborting.")
    if not data.startswith(b"%PDF"):
        raise RuntimeError("Downloaded file is not a PDF (IRS site may have returned an error page).")
    tmp = dest.with_suffix(".pdf.part")
    tmp.write_bytes(data)
    found = form_year(tmp)
    if found != year:
        tmp.unlink()
        raise FormYearMismatch(f"irs.gov did not return the {year} Form 1040 (it returned {found or 'an unknown form'}). "
                               "Nothing was saved or filled. Try again after the IRS posts the new form.")
    tmp.replace(dest)
    return dest


class FormNotAvailable(RuntimeError):
    """No blank Form 1040 for the requested year ships with ArcaTax (the IRS may not have published it yet)."""


def bundled_form(year: int) -> Path | None:
    """The blank Form 1040 shipped with ArcaTax for ``year``, verified against its pinned SHA-256; None if not shipped."""
    return bundled_copy("f1040", year)


def resolve_template(year: int, allow_download: bool = False) -> Path:
    """Bundled (checksum-verified) form first, then a form for this year in templates/irs_blank (``f1040_<year>.pdf``,
    or an ``f1040.pdf`` the user placed there), then - only if explicitly allowed - a one-time download from irs.gov.
    A form for another year is skipped, never overwritten."""
    b = bundled_form(year)
    if b is not None:
        return b
    for user in (blank_form_path(year), templates_dir() / "f1040.pdf"):
        if user.exists() and form_year(user) == year:
            return user
    if allow_download:
        return ensure_blank_form(blank_form_path(year), force=True, year=year)
    raise FormNotAvailable(
        f"ArcaTax does not include a blank {year} Form 1040 yet (the IRS publishes each year's form late in the "
        "year). The numbers from calculate_1040_return and the filing guide are still valid. Try again after a "
        "ArcaTax update, or enter the numbers into the IRS's Free File Fillable Forms or your tax software.")


def load_field_map(year: int = 2026) -> dict[str, dict[str, Any]]:
    with open(field_map_path(year), encoding="utf-8") as fh:
        return json.load(fh)["fields"]


def _fmt(v: Any) -> str:
    d = v if isinstance(v, Decimal) else Decimal(str(v))
    return str(int(d.quantize(Decimal(1))))


class FormYearMismatch(RuntimeError):
    """The blank form on disk is not for the tax year being filled."""


def _leaf(name: str) -> str:
    """'topmostSubform[0].Page1[0].f1_47[0]' -> 'f1_47'."""
    return re.sub(r"\[\d+\]$", "", name.rsplit(".", 1)[-1])


def xfa_descriptions(reader: PdfReader) -> dict[str, str]:
    """IRS forms are XFA hybrids whose AcroForm fields carry no /TU tooltip; the human-readable
    description ('1a. Total amount from Form(s) W-2...') lives in the XFA template instead.
    Returns {leaf field name: description}."""
    try:
        xfa = reader.trailer["/Root"]["/AcroForm"].get("/XFA")
    except Exception:
        return {}
    if not xfa:
        return {}
    template = ""
    for i in range(0, len(xfa) - 1, 2):
        if str(xfa[i]) == "template":
            template = xfa[i + 1].get_object().get_data().decode("utf-8", "replace")
    out: dict[str, str] = {}
    for m in re.finditer(r'<field name="([^"]+)"(.*?)</field\s*>', template, re.S):
        sp = re.search(r"<speak[^>]*>(.*?)</speak", m.group(2), re.S)
        if sp:
            out[m.group(1)] = " ".join(html.unescape(sp.group(1)).split())
    return out


def field_descriptions(reader: PdfReader, pdf_fields: dict[str, Any] | None = None) -> dict[str, str]:
    """{qualified field name: description}, from /TU when present, else from the XFA template."""
    pdf_fields = pdf_fields if pdf_fields is not None else (reader.get_fields() or {})
    xfa = xfa_descriptions(reader)
    return {name: str(f.get("/TU") or xfa.get(_leaf(name), "")) for name, f in pdf_fields.items()}


def resolve_fields(pdf_fields: dict[str, Any], field_map: dict[str, dict[str, Any]],
                   result_keys: set[str],
                   descriptions: dict[str, str] | None = None) -> tuple[dict[str, list[str]], list[str]]:
    """Return ({result_key: [pdf field names]}, [result keys with no match])."""
    tips = descriptions if descriptions is not None else {n: str(f.get("/TU", "")) for n, f in pdf_fields.items()}
    matched: dict[str, list[str]] = {}
    missing: list[str] = []
    for key, spec in field_map.items():
        if key not in result_keys:
            continue
        names: list[str] = []
        exact = spec.get("field")
        if exact:
            if exact in pdf_fields:
                names = [exact]
        elif spec.get("tooltip"):
            rx = re.compile(spec["tooltip"])
            names = [n for n, tip in tips.items() if rx.search(tip)]
        if names:
            matched[key] = names
        else:
            missing.append(key)
    return matched, missing


def write_filled(reader: PdfReader, values: dict[str, str], out_path: Path) -> None:
    """Write a copy of the form with ``values`` ({qualified field name: text, or '/1' style state for a checkbox}),
    readable only by this user."""
    writer = PdfWriter(clone_from=reader)
    for page in writer.pages:
        writer.update_page_form_field_values(page, values, auto_regenerate=False)
    writer.set_need_appearances_writer(True)
    acro = writer._root_object.get("/AcroForm")  # drop XFA so viewers use the AcroForm values
    acro = acro.get_object() if acro is not None else None
    if acro is not None and "/XFA" in acro:
        del acro["/XFA"]
    with open(out_path, "wb") as fh:
        writer.write(fh)
    try:
        out_path.chmod(0o600)
    except OSError:
        pass


def fill_form_1040(result: dict[str, Any], out_path: Path | None = None, template: Path | None = None,
                   year: int = 2026, download: bool = False, allow_year_mismatch: bool = False) -> dict[str, Any]:
    """Write ``returns/2026_Form1040_Draft.pdf``. Returns a report incl. unmatched keys.
    The blank form comes from the copy bundled with ArcaTax; downloading from irs.gov happens only if
    ``download=True`` (off by default)."""
    template = template or resolve_template(year, allow_download=download)
    out_path = out_path or (returns_dir() / f"{year}_Form1040_Draft.pdf")
    ensure_private_dir(out_path.parent)

    reader = PdfReader(str(template))
    pdf_fields = reader.get_fields() or {}
    if not pdf_fields:
        raise RuntimeError("The template PDF has no fillable AcroForm fields.")

    warnings: list[str] = []
    if form_year(template) != year and not allow_year_mismatch:
        raise FormYearMismatch(
            f"The blank Form 1040 in {template} is not the {year} form (the IRS may not have published it "
            f"yet and still serves the previous year's). Numbers were NOT written, to avoid putting {year} "
            "figures on the wrong year's lines. Try again after the IRS posts the new form, or use your tax "
            "software for the final return.")

    field_map = load_field_map(year)
    keys = {k for k, v in result.items() if isinstance(v, (int, Decimal, float)) and not isinstance(v, bool)}
    matched, missing = resolve_fields(pdf_fields, field_map, keys, field_descriptions(reader, pdf_fields))

    values: dict[str, str] = {}
    for key, names in matched.items():
        for n in names:
            values[n] = _fmt(result[key])

    write_filled(reader, values, out_path)
    if missing:
        warnings.append("No PDF field matched these result keys (update rules/2026/f1040_field_map.json): "
                        + ", ".join(sorted(missing)))
    untested = [] if is_tested(template, "f1040", year) else ["Form 1040"]
    return {"untested": untested, "path": str(out_path), "fields_filled": len(values), "keys_filled": sorted(matched),
            "keys_unmatched": sorted(missing), "warnings": warnings}


def inspect_pdf(template: Path | None = None) -> list[tuple[str, str]]:
    template = template or resolve_template(2026, allow_download=True)
    reader = PdfReader(str(template))
    return list(field_descriptions(reader).items())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Helpers for the IRS Form 1040 PDF template.")
    ap.add_argument("--download", action="store_true",
                    help="download the blank Form 1040 from irs.gov into templates/irs_blank (explicit, optional)")
    ap.add_argument("--inspect", action="store_true", help="list AcroForm field names and tooltips")
    args = ap.parse_args(argv)
    if args.download:
        print(ensure_blank_form(force=True))
    if args.inspect:
        for name, tip in inspect_pdf():
            print(f"{name}\t{tip}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
