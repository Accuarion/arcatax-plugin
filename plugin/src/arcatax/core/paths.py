"""Filesystem layout. All tax data stays under one root directory on the user's machine.

The root is, in order:
  1. ``$ARCATAX_HOME`` if set;
  2. the repository root, when running from a source checkout (developers);
  3. ``~/ArcaTax`` (a visible folder in the user's home) - what plugin and pip users get.
Claude Desktop launches MCP servers with an unpredictable working directory, so we never
rely on the CWD.

Safety rule: a plugin's folder (``$CLAUDE_PLUGIN_ROOT``) is replaced on every update, so
tax data is NEVER placed inside it. If 1 or 2 resolve inside the plugin folder they are
ignored and ``~/ArcaTax`` is used.
"""

from __future__ import annotations

import os
from pathlib import Path


# This file is src/arcatax/core/paths.py. _PACKAGE_DIR is the installed ``arcatax`` package (where the wheel puts
# _bundled_rules/_bundled_skills/_bundled_forms); _SOURCE_ROOT is the repository root in a source checkout.
_PACKAGE_DIR = Path(__file__).resolve().parents[1]
_SOURCE_ROOT = Path(__file__).resolve().parents[3]


def default_home() -> Path:
    return Path.home() / "ArcaTax"


def _checkout_root() -> Path | None:
    root = _SOURCE_ROOT
    if (root / "pyproject.toml").exists() and (root / "rules").is_dir():
        return root
    return None


def plugin_root() -> Path | None:
    env = os.environ.get("CLAUDE_PLUGIN_ROOT")
    return Path(env).expanduser().resolve() if env else None


def is_inside(child: Path, parent: Path) -> bool:
    child, parent = child.resolve(), parent.resolve()
    return child == parent or parent in child.parents


def resolve_home() -> tuple[Path, str]:
    """Return (data root, how it was chosen: env | checkout | default | default-overrode-plugin-folder)."""
    pr = plugin_root()
    env = os.environ.get("ARCATAX_HOME")
    overrode = False
    if env:
        p = Path(env).expanduser().resolve()
        if not (pr and is_inside(p, pr)):
            return p, "env"
        overrode = True
    co = _checkout_root()
    if co and not (pr and is_inside(co, pr)):
        return co, "checkout"
    if co and pr:
        overrode = True
    return default_home(), "default-overrode-plugin-folder" if overrode else "default"


def project_root() -> Path:
    return resolve_home()[0]


def skill_text(name: str = "tax-interview") -> str | None:
    """A skill's body (frontmatter stripped), from a checkout or the wheel. Default: the tax-interview skill."""
    candidates = [_SOURCE_ROOT / "skills" / name / "SKILL.md",
                  _PACKAGE_DIR / "_bundled_skills" / name / "SKILL.md"]
    for c in candidates:
        if c.exists():
            text = c.read_text(encoding="utf-8")
            if text.startswith("---"):
                parts = text.split("---", 2)
                if len(parts) == 3:
                    text = parts[2]
            return text.strip()
    return None


def user_data_dir() -> Path:
    return project_root() / "user_data"


def returns_dir() -> Path:
    return project_root() / "returns"


# Business returns (Forms 1120-S / 1065 / 1120) keep their data apart from the personal return, under the same root.
# Only the business server reads or writes the returns in these folders. The personal server reads just the K-1s the
# user finished, in business_data/handoff/ (core/k1_handoff.py), and the purge tools can delete everything.
def business_data_dir() -> Path:
    return project_root() / "business_data"


def business_returns_dir() -> Path:
    return project_root() / "business_returns"


def business_docs_dir() -> Path:
    return project_root() / "business_docs"


def templates_dir() -> Path:
    return project_root() / "templates" / "irs_blank"


def state_path(year: int) -> Path:
    return user_data_dir() / f"return_{year}.json"


def rules_path(year: int) -> Path:
    candidates = [
        project_root() / "rules" / str(year) / "federal_1040.yaml",
        _SOURCE_ROOT / "rules" / str(year) / "federal_1040.yaml",
        _PACKAGE_DIR / "_bundled_rules" / str(year) / "federal_1040.yaml",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"No rules file for tax year {year}; looked in: {candidates}")


def checklist_path(year: int) -> Path:
    """The intake checklist for a tax year (what to suggest; it never changes a number)."""
    rel = Path("rules") / str(year) / "checklist.yaml"
    candidates = [project_root() / rel, _SOURCE_ROOT / rel, _PACKAGE_DIR / "_bundled_rules" / str(year) / "checklist.yaml"]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"No checklist for tax year {year}; looked in: {candidates}")


def business_rules_path(year: int, form: str) -> Path:
    """Rules for a business return, e.g. ``business_rules_path(2026, "form_1120s")``."""
    rel = Path("rules") / str(year) / "business" / f"{form}.yaml"
    candidates = [project_root() / rel, _SOURCE_ROOT / rel,
                  _PACKAGE_DIR / "_bundled_rules" / str(year) / "business" / f"{form}.yaml"]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"No {form} rules for tax year {year}; looked in: {candidates}")


def bundled_forms_dir() -> Path | None:
    """Folder holding the IRS blank forms shipped with ArcaTax (and their pinned checksums)."""
    for c in (_SOURCE_ROOT / "forms", _PACKAGE_DIR / "_bundled_forms"):
        if (c / "manifest.json").exists():
            return c
    return None


def field_map_path(year: int) -> Path:
    candidates = [
        project_root() / "rules" / str(year) / "f1040_field_map.json",
        _SOURCE_ROOT / "rules" / str(year) / "f1040_field_map.json",
        _PACKAGE_DIR / "_bundled_rules" / str(year) / "f1040_field_map.json",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise FileNotFoundError(f"No PDF field map for tax year {year}; looked in: {candidates}")


def ensure_private_dir(path: Path) -> Path:
    """Create ``path`` readable only by the current user (it holds tax data)."""
    path.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path, 0o700)
    except OSError:  # e.g. Windows
        pass
    return path
