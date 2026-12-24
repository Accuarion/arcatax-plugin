"""Housekeeping for the user's private data folder: location report, snapshots, purge."""

from __future__ import annotations

import os
import secrets
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .paths import (
    business_data_dir,
    business_returns_dir,
    ensure_private_dir,
    is_inside,
    plugin_root,
    resolve_home,
    returns_dir,
    user_data_dir,
)

MARKER_NAME = ".arcatax-home"
PURGE_PHRASE = "DELETE ALL ARCATAX DATA"
SNAPSHOT_KEEP = 10
SNAPSHOT_MIN_INTERVAL_S = 300  # at most one snapshot per 5 minutes so a busy interview doesn't rotate them all out


def new_marker_id() -> str:
    """Random id, letters only (a hex id with long digit runs would look like an identifier to the privacy scrubber)."""
    return secrets.token_hex(8).translate(str.maketrans("0123456789", "ghijklmnop"))


def display_path(p: Path) -> str:
    """Home-relative form ('~/ArcaTax') so tool output never includes the OS username."""
    try:
        return "~/" + p.resolve().relative_to(Path.home().resolve()).as_posix()
    except ValueError:
        return "<custom location outside your home folder>"


def hide_home(obj: Any) -> Any:
    """A copy of a tool result with the home folder written as "~" in every string, so file paths and error messages
    do not carry the OS username."""
    if isinstance(obj, str):
        for home in sorted({str(Path.home().resolve()), str(Path.home())}, key=len, reverse=True):
            if len(home) > 1:
                obj = obj.replace(home + os.sep, "~" + os.sep)
        return obj
    if isinstance(obj, dict):
        return {k: hide_home(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [hide_home(v) for v in obj]
    return obj


def home_info() -> dict[str, Any]:
    """Where data lives and whether that location looks safe and persistent."""
    root, source = resolve_home()
    pr = plugin_root()
    info: dict[str, Any] = {
        "data_dir": display_path(root),
        "chosen_by": source,
        "inside_plugin_folder": bool(pr and is_inside(root, pr)),
        "writable": False,
    }
    try:
        ensure_private_dir(root)
        marker = root / MARKER_NAME
        created_now = False
        if not marker.exists():
            marker.write_text(f"{new_marker_id()}\n{datetime.now(timezone.utc).isoformat(timespec='seconds')}\n")
            created_now = True
        lines = marker.read_text().split()
        info.update(writable=True, home_marker_id=lines[0][:8], home_first_created=lines[1] if len(lines) > 1 else None,
                    home_created_this_session=created_now)
    except OSError as exc:
        info["error"] = f"{type(exc).__name__}"
    return info


def rotate_snapshot(state_file: Path) -> Path | None:
    """Copy the existing return into user_data/backups/ before it is overwritten (rate-limited, keeps 10)."""
    if not state_file.exists():
        return None
    bdir = ensure_private_dir(state_file.parent / "backups")
    existing = sorted(bdir.glob("return_*.json"))
    if existing and time.time() - existing[-1].stat().st_mtime < SNAPSHOT_MIN_INTERVAL_S:
        return None
    dest = bdir / f"return_{datetime.now():%Y%m%d-%H%M%S-%f}.json"
    shutil.copy2(state_file, dest)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    for old in sorted(bdir.glob("return_*.json"))[:-SNAPSHOT_KEEP]:
        old.unlink(missing_ok=True)
    return dest


def _count_files(d: Path) -> int:
    return sum(1 for p in d.rglob("*") if p.is_file()) if d.is_dir() else 0


# Three purge scopes (approved 2026-11-12). Each phrase must be typed by the user, never filled in by Claude.
PURGE_PHRASES = {
    "all": PURGE_PHRASE,                               # personal and business data
    "personal": "DELETE ARCATAX PERSONAL DATA",
    "business": "DELETE ARCATAX BUSINESS DATA",
}
_NOT_DELETED = ["your original documents in the tax_docs and business_docs folders (delete those yourself)",
                "the ArcaTax program itself"]


def scope_for_phrase(confirmation: str, allowed: tuple[str, ...]) -> str | None:
    """The purge scope an exactly typed phrase selects, if that scope is allowed here; otherwise None."""
    for scope in allowed:
        if confirmation == PURGE_PHRASES[scope]:
            return scope
    return None


def _scope_dirs(scope: str) -> list[Path]:
    personal = [user_data_dir(), returns_dir()]
    business = [business_data_dir(), business_returns_dir()]
    return {"personal": personal, "business": business, "all": personal + business}[scope]


def purge_preview(scope: str = "all") -> dict[str, Any]:
    out: dict[str, Any] = {"scope": scope}
    if scope in ("all", "personal"):
        out["return_and_pending_and_snapshots_files"] = _count_files(user_data_dir())
        out["exported_files"] = _count_files(returns_dir())
    if scope in ("all", "business"):
        out["business_return_files"] = _count_files(business_data_dir())
        out["business_exported_files"] = _count_files(business_returns_dir())
    out["not_deleted"] = list(_NOT_DELETED)
    return out


def purge(scope: str) -> dict[str, Any]:
    """Delete the folders of one scope: personal = user_data/ and returns/; business = business_data/ and
    business_returns/; all = both. Original documents are never touched. Normal file deletion, not a forensic
    wipe: on SSDs and journaling filesystems deleted data may remain recoverable until overwritten."""
    if scope not in PURGE_PHRASES:
        raise ValueError(f"unknown purge scope {scope!r}")
    root, _ = resolve_home()
    deleted = purge_preview(scope)
    for d in _scope_dirs(scope):
        if d.is_symlink():
            d.unlink()
        elif d.exists():
            if d.resolve().parent != root.resolve():
                raise RuntimeError("Refusing to delete: data folder is not where expected.")
            shutil.rmtree(d)
    if scope == "all":
        (root / MARKER_NAME).unlink(missing_ok=True)
    return {"removed": deleted}


def purge_all() -> dict[str, Any]:
    """Delete everything ArcaTax saved (personal and business). Kept for callers of the original API."""
    return purge("all")
