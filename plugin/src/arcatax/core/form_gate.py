"""Whether a return may be filed yet: every form it needs must be an IRS final that this release of ArcaTax was tested with.

``forms/manifest.json`` is the only thing that unlocks filing. ``forms`` pins, by SHA-256, the final blank IRS forms
ArcaTax was tested with and fills; a blank that doesn't match (a draft, or a later revision) is not tested. ``by_hand``
lists forms the user completes elsewhere that were final when the release was made. A form in neither list is not final
as far as ArcaTax knows. Nothing here goes online: a form the IRS posts or changes later counts only after a plugin
update (``scripts/bundle_irs_form.py``), so its field map and math get retested. The PDFs are not shipped in the plugin
(the plugin directory takes text files only); they are downloaded from irs.gov when the user agrees.

Interviews, estimates and filing guides always work. While a return is not ready, its PDFs are stamped
NOT FOR FILING. Any future e-file path must call ``readiness`` and refuse when ``filing_ready`` is false.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from .paths import bundled_forms_dir

STAMP = "NOT FOR FILING"


class FormIntegrityError(RuntimeError):
    """A bundled form does not match its pinned checksum."""


def manifest() -> dict[str, Any]:
    d = bundled_forms_dir()
    if d is None or not (d / "manifest.json").exists():
        return {}
    return json.loads((d / "manifest.json").read_text(encoding="utf-8"))


def _entry(stem: str, year: int) -> dict[str, str]:
    return manifest().get("forms", {}).get(str(year), {}).get(stem, {})


def bundled_copy(stem: str, year: int) -> Path | None:
    """A blank form kept beside the manifest, checksum verified; None if only its checksum is pinned."""
    entry = _entry(stem, year)
    if "file" not in entry:
        return None
    f = bundled_forms_dir() / entry["file"]
    if not f.is_file() or hashlib.sha256(f.read_bytes()).hexdigest() != entry["sha256"]:
        raise FormIntegrityError(f"The bundled {year} form {stem} failed its checksum; reinstall ArcaTax.")
    return f


def is_tested(path: Path, stem: str, year: int) -> bool:
    """Whether this blank form is byte for byte the final one ArcaTax was tested with."""
    return _entry(stem, year).get("sha256") == hashlib.sha256(Path(path).read_bytes()).hexdigest()


def readiness(needed: dict[str, str], year: int, untested: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    """``needed`` is {irs.gov file stem: form name} for every form this return needs; ``untested`` names the forms
    just filled from a blank that is not the tested one."""
    listed = manifest()
    known = set(listed.get("forms", {}).get(str(year), {})) | set(listed.get("by_hand", {}).get(str(year), []))
    waiting = [name for stem, name in needed.items() if stem not in known]
    waiting += [name for name in untested if name not in waiting]
    if not waiting:
        return {"filing_ready": True, "waiting_on": []}
    return {"filing_ready": False, "waiting_on": waiting,
            "message": f"NOT READY TO FILE. This return needs {', '.join(waiting)}, and this version of ArcaTax does not "
                       f"have a tested IRS final {year} version. The interview and estimates still work, and any PDF is "
                       f"stamped {STAMP}. Do not file. Update ArcaTax after the IRS posts the final forms."}


def stamp(path: Path) -> None:
    """Print NOT FOR FILING across every page of a filled PDF. The file is removed if that fails."""
    path = Path(path)
    try:
        writer = PdfWriter(clone_from=PdfReader(str(path)))
        for page in writer.pages:
            w, h = float(page.mediabox.width), float(page.mediabox.height)
            overlay = PdfWriter().add_blank_page(width=w, height=h)
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica-Bold")})
            overlay[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/ArcaStamp"): font})})
            stream = DecodedStreamObject()
            # red, 64 pt, rotated 45 degrees, centred
            stream.set_data(f"q 0.85 0.1 0.1 rg BT /ArcaStamp 64 Tf 0.7071 0.7071 -0.7071 0.7071 "
                            f"{w / 2 - 190:.0f} {h / 2 - 210:.0f} Tm ({STAMP}) Tj ET Q".encode("ascii"))
            overlay[NameObject("/Contents")] = stream
            page.merge_page(overlay)
        with open(path, "wb") as fh:
            writer.write(fh)
    except Exception:
        path.unlink(missing_ok=True)
        raise


def mark_guide(guide: dict[str, Any], ready: dict[str, Any]) -> None:
    """Add the filing status to a filing guide. A guide that is not ready says so under its title and offers no way to
    file."""
    guide.update(ready)
    if ready["filing_ready"]:
        return
    banner = f"**{ready['message']}**"
    if "how_to_file" in guide:
        guide["how_to_file"] = [ready["message"]]
    if "markdown" in guide:
        text = "\n".join(line for line in guide["markdown"].split("\n") if not line.startswith("Ways to file:"))
        title, _, rest = text.partition("\n")
        guide["markdown"] = f"{title}\n\n{banner}\n{rest}"
