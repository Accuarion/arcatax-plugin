"""Maintainer tool: refresh the generated parts of plugin/, the folder the Claude plugin ships.

    python scripts/build_plugin.py            # copy, then run `uv lock --project plugin` if dependencies changed
    python scripts/build_plugin.py --check    # change nothing; exit 1 if plugin/ is out of date

People who install the plugin get only plugin/, so the code it runs has to be inside it. The source of truth stays
in src/, rules/, skills/ and forms/. The installer is not copied.
Hand-written files (plugin.json, README.md, pyproject.toml, server.py, uv.lock) are never touched.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugin"
GENERATED_DIRS = ("src", "skills")


def expected_files() -> dict[str, Path]:
    """{path inside plugin/: source file}."""
    pkg, out = ROOT / "src" / "arcatax", {"LICENSE": ROOT / "LICENSE"}
    out["src/arcatax/__init__.py"] = pkg / "__init__.py"
    for sub in ("core", "personal", "business", "state", "state/hooks"):
        for f in sorted((pkg / sub).glob("*.py")):
            out[f"src/arcatax/{sub}/{f.name}"] = f
    for f in sorted((ROOT / "rules").rglob("*")):
        if f.is_file() and not f.name.startswith("."):
            out[f"src/arcatax/_bundled_rules/{f.relative_to(ROOT / 'rules').as_posix()}"] = f
    out["src/arcatax/_bundled_forms/manifest.json"] = ROOT / "forms" / "manifest.json"
    for f in sorted((ROOT / "forms").glob("*/*.pdf")):
        out[f"src/arcatax/_bundled_forms/{f.parent.name}/{f.name}"] = f
    for skill in ("tax-interview", "business-interview", "setup"):
        out[f"skills/{skill}/SKILL.md"] = ROOT / "skills" / skill / "SKILL.md"
    return out


def actual_files() -> set[str]:
    found = {"LICENSE"} if (PLUGIN / "LICENSE").is_file() else set()
    for d in GENERATED_DIRS:
        found |= {f.relative_to(PLUGIN).as_posix() for f in (PLUGIN / d).rglob("*")
                  if f.is_file() and "__pycache__" not in f.parts and f.name != ".DS_Store"}
    return found


def problems() -> list[str]:
    want, have = expected_files(), actual_files()
    return ([f"missing: {p}" for p in sorted(set(want) - have)] + [f"not expected: {p}" for p in sorted(have - set(want))]
            + [f"out of date: {p}" for p in sorted(set(want) & have) if (PLUGIN / p).read_bytes() != want[p].read_bytes()])


def build() -> None:
    want = expected_files()
    for p in actual_files() - set(want):
        (PLUGIN / p).unlink()
    for p, source in want.items():
        (PLUGIN / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, PLUGIN / p)


if __name__ == "__main__":
    if "--check" not in sys.argv[1:]:
        build()
    bad = problems()
    print("\n".join(bad) or "plugin/ is up to date")
    sys.exit(1 if bad else 0)
