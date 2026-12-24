"""Maintainer tool: pin the final blank IRS forms for a tax year, by SHA-256, in forms/manifest.json. This unlocks filing.

    python scripts/bundle_irs_form.py 2026            # every form ArcaTax fills
    python scripts/bundle_irs_form.py 2026 f8949      # only these (irs.gov file stems)

Downloads https://www.irs.gov/pub/irs-pdf/<stem>.pdf (final forms; drafts live under irs-dft) and REFUSES a form whose
first page is not the right year, that says it is a draft, or whose fields no longer match ArcaTax's field map (check the
math and the map first). After adding forms, move anything now final into "by_hand" in forms/manifest.json by hand, run
the tests, run scripts/build_plugin.py and release. End users never run this.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import urllib.request
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from arcatax.business import pdf_forms  # noqa: E402
from arcatax.core import pdf_filler  # noqa: E402
from arcatax.personal import schedule_pdfs  # noqa: E402


def stems() -> list[str]:
    return ["f1040"] + [f[1] for f in schedule_pdfs.FORMS.values()] + list(pdf_forms.STEMS.values())


def problem(stem: str, path: Path, year: int) -> str:
    """Why this blank form cannot be shipped as the tested ``year`` form, or "" if it can."""
    reader = PdfReader(str(path))
    if any("NOT FOR FILING" in " ".join((p.extract_text() or "").split()).upper() for p in reader.pages):
        return "it is a draft"
    fields = reader.get_fields() or {}
    found = pdf_filler.field_descriptions(reader, fields)
    if stem == "f1040":
        if pdf_filler.form_year(path) != year:
            return f"it is not the {year} form"
        fmap = pdf_filler.load_field_map(year)
        missing = pdf_filler.resolve_fields(fields, fmap, set(fmap), found)[1]
        return f"no field matches {', '.join(missing)}" if missing else ""
    personal = {f[1]: key for key, f in schedule_pdfs.FORMS.items()}
    if stem in personal:
        key = personal[stem]
        if schedule_pdfs.printed_year(key, path) != schedule_pdfs.REVISIONS.get(key, year):
            return f"it is not the {year} form"
        fmap = schedule_pdfs.field_map(year)[key]
    else:
        key = next(k for k, s in pdf_forms.STEMS.items() if s == stem)
        if pdf_forms.printed_year(key, path) != year:
            return f"it is not the {year} form"
        fmap = pdf_forms.field_map(year)[key]
    bad = [line for line, f in fmap.items() if f["field"] not in fields or found[f["field"]] != f["description"]]
    return f"the fields for lines {', '.join(bad)} changed" if bad else ""


def main(year: int, wanted: list[str]) -> int:
    manifest_path = ROOT / "forms" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest["forms"].setdefault(str(year), {})
    failed = 0
    for stem in wanted or stems():
        req = urllib.request.Request(f"https://www.irs.gov/pub/irs-pdf/{stem}.pdf",
                                     headers={"User-Agent": "arcatax-maintainer/1.0"})
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310 (https, irs.gov only)
            data = resp.read(10 * 1024 * 1024 + 1)
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / f"{stem}.pdf"
            candidate.write_bytes(data)
            why = ("it is not a PDF or is too large" if not data.startswith(b"%PDF") or len(data) > 10 * 1024 * 1024
                   else problem(stem, candidate, year))
        if why:
            print(f"{stem}: not pinned, {why}.", file=sys.stderr)
            failed += 1
            continue
        entries[stem] = {"sha256": hashlib.sha256(data).hexdigest()}
        print(f"{stem}: pinned ({len(data):,} bytes)")
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return 1 if failed else 0


if __name__ == "__main__":
    if len(sys.argv) < 2 or not sys.argv[1].isdigit():
        sys.exit("usage: python scripts/bundle_irs_form.py <tax year> [form stem ...]")
    sys.exit(main(int(sys.argv[1]), sys.argv[2:]))
