"""One-command setup: register ArcaTax with Claude Desktop.

    arcatax-setup               # or: python -m arcatax.installer

What it does, and nothing else:
  1. finds Claude Desktop's ``claude_desktop_config.json`` for your OS;
  2. makes a timestamped backup copy next to it;
  3. adds (or updates) ONLY the ``mcpServers.arcatax`` entry, leaving every other server and setting alone;
  4. creates your private data folder (default ``~/ArcaTax``).
If the existing config is not valid JSON it refuses to touch it. Nothing is sent over the network.
"""

from __future__ import annotations

import argparse
import copy
import glob
import json
import os
import platform
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from .core.paths import default_home, ensure_private_dir

SERVER_NAME = "arcatax"


class SetupError(Exception):
    """A problem the user can act on; printed without a traceback."""


# ---------------------------------------------------------------------------
# locating the config
# ---------------------------------------------------------------------------
def config_path_candidates(system: str | None = None, env: dict[str, str] | None = None,
                           home: Path | None = None) -> list[Path]:
    system = system or platform.system()
    env = os.environ if env is None else env
    home = home or Path.home()
    if system == "Darwin":
        return [home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"]
    if system == "Windows":
        out: list[Path] = []
        if env.get("APPDATA"):
            out.append(Path(env["APPDATA"]) / "Claude" / "claude_desktop_config.json")
        if env.get("LOCALAPPDATA"):  # Microsoft Store build keeps its profile in a package folder
            pattern = str(Path(env["LOCALAPPDATA"]) / "Packages" / "Claude_*" / "LocalCache" / "Roaming"
                          / "Claude" / "claude_desktop_config.json")
            out.extend(Path(p) for p in sorted(glob.glob(pattern)))
        return out
    # Claude Desktop has no official Linux build; this is the XDG location community builds use.
    base = Path(env.get("XDG_CONFIG_HOME") or home / ".config")
    return [base / "Claude" / "claude_desktop_config.json"]


def find_config_path(system: str | None = None, env: dict[str, str] | None = None,
                     home: Path | None = None) -> Path:
    """Prefer a config file that already exists; otherwise the first candidate whose app folder exists."""
    cands = config_path_candidates(system, env, home)
    if not cands:
        raise SetupError("Could not work out where Claude Desktop keeps its settings on this computer. "
                         "Re-run with --config <path to claude_desktop_config.json>.")
    for c in cands:
        if c.exists():
            return c
    for c in cands:
        if c.parent.exists():
            return c
    raise SetupError(
        "Claude Desktop does not seem to be installed (its settings folder was not found).\n"
        f"  Looked for: {cands[0].parent}\n"
        "Install Claude Desktop from https://claude.com/download, open it once, then run this again.\n"
        "(Advanced: pass --config <path> to point at the settings file yourself.)")


# ---------------------------------------------------------------------------
# building the entry
# ---------------------------------------------------------------------------
def build_server_entry(data_home: Path, python: str | None = None) -> dict[str, Any]:
    """Launch with this very Python (``-m``) so it works no matter what is on PATH."""
    return {
        "command": python or sys.executable,
        "args": ["-m", "arcatax.mcp_server"],
        "env": {"ARCATAX_HOME": str(data_home)},
    }


def merge_config(existing: dict[str, Any] | None, entry: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """Return (new_config, action) where action is 'added', 'updated' or 'unchanged'. Pure function."""
    cfg = copy.deepcopy(existing) if existing else {}
    if not isinstance(cfg, dict):
        raise SetupError("The Claude Desktop config is not a JSON object; refusing to modify it.")
    servers = cfg.get("mcpServers")
    if servers is None:
        servers = {}
    if not isinstance(servers, dict):
        raise SetupError("'mcpServers' in the Claude Desktop config is not an object; refusing to modify it.")
    if SERVER_NAME not in servers:
        action = "added"
    elif servers[SERVER_NAME] == entry:
        action = "unchanged"
    else:
        action = "updated"
    servers[SERVER_NAME] = entry
    cfg["mcpServers"] = servers
    return cfg, action


def remove_from_config(existing: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    cfg = copy.deepcopy(existing)
    servers = cfg.get("mcpServers")
    if isinstance(servers, dict) and SERVER_NAME in servers:
        del servers[SERVER_NAME]
        return cfg, True
    return cfg, False


# ---------------------------------------------------------------------------
# file operations
# ---------------------------------------------------------------------------
def read_config(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    text = path.read_text(encoding="utf-8-sig")  # tolerate a BOM written by Windows editors
    if not text.strip():
        return {}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SetupError(
            f"Your Claude Desktop config at {path} is not valid JSON ({exc.msg}, line {exc.lineno}).\n"
            "Nothing was changed. Fix or delete that file, then run this again.") from exc
    return data


def backup(path: Path) -> Path | None:
    if not path.exists():
        return None
    dest = path.with_name(f"{path.name}.arcatax-backup-{datetime.now():%Y%m%d-%H%M%S}")
    shutil.copy2(path, dest)
    return dest


def write_config_atomic(path: Path, cfg: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".arcatax-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------
def run(config: Path | None = None, data_home: Path | None = None, dry_run: bool = False,
        uninstall: bool = False, out=print) -> int:
    path = config or find_config_path()
    data_home = (data_home or Path(os.environ.get("ARCATAX_HOME") or default_home())).expanduser().resolve()
    existing = read_config(path)

    if uninstall:
        if existing is None:
            out(f"Nothing to do: {path} does not exist.")
            return 0
        new_cfg, removed = remove_from_config(existing)
        if not removed:
            out("ArcaTax was not registered with Claude Desktop. Nothing changed.")
            return 0
        if dry_run:
            out(f"[dry run] would remove '{SERVER_NAME}' from {path}")
            return 0
        bk = backup(path)
        write_config_atomic(path, new_cfg)
        out(f"Removed ArcaTax from Claude Desktop. Backup: {bk}\nYour tax data in {data_home} was NOT deleted.")
        return 0

    entry = build_server_entry(data_home)
    new_cfg, action = merge_config(existing, entry)
    others = [k for k in new_cfg.get("mcpServers", {}) if k != SERVER_NAME]
    out(f"Claude Desktop config: {path}")
    out(f"Your private tax folder: {data_home}")
    if others:
        out(f"Other servers kept untouched: {', '.join(others)}")

    if dry_run:
        verb = {"added": "add", "updated": "update", "unchanged": "leave as is"}[action]
        out(f"[dry run] would {verb} the '{SERVER_NAME}' entry:")
        out(json.dumps({SERVER_NAME: entry}, indent=2))
        return 0

    if action == "unchanged":
        out("ArcaTax is already set up. Nothing to change.")
    else:
        bk = backup(path)
        write_config_atomic(path, new_cfg)
        out(f"ArcaTax {action}." + (f" Backup of your old settings: {bk}" if bk else ""))
    ensure_private_dir(data_home)
    out("")
    out("Done. Next: fully quit Claude Desktop (not just close the window) and open it again.")
    out('Then start a chat and say: "Help me prepare my 2026 federal tax return with ArcaTax."')
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="arcatax-setup",
        description="Register the local ArcaTax tax server with Claude Desktop without touching your other settings.")
    ap.add_argument("--dry-run", action="store_true", help="show what would change; write nothing")
    ap.add_argument("--uninstall", action="store_true", help="remove ArcaTax from Claude Desktop (keeps your data)")
    ap.add_argument("--config", type=Path, help="path to claude_desktop_config.json (auto-detected by default)")
    ap.add_argument("--data-dir", type=Path, help=f"where your tax data lives (default: {default_home()})")
    args = ap.parse_args(argv)
    try:
        return run(args.config, args.data_dir, args.dry_run, args.uninstall)
    except SetupError as exc:
        print(f"\nSetup stopped: {exc}", file=sys.stderr)
        return 1
    except PermissionError as exc:
        print(f"\nSetup stopped: no permission to write {exc.filename}. Close Claude Desktop and try again.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
