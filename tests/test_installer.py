import json
from pathlib import Path

import pytest

from arcatax import installer
from arcatax.installer import SetupError, config_path_candidates, find_config_path, merge_config, run

ENTRY = {"command": "/py", "args": ["-m", "arcatax.mcp_server"], "env": {"ARCATAX_HOME": "/data"}}


def test_config_locations():
    home = Path("/Users/me")
    assert config_path_candidates("Darwin", {}, home) == [
        home / "Library/Application Support/Claude/claude_desktop_config.json"]
    win = config_path_candidates("Windows", {"APPDATA": r"C:\Users\me\AppData\Roaming"}, home)
    assert win[0].name == "claude_desktop_config.json" and "Claude" in win[0].parts


def test_merge_preserves_other_servers_and_settings():
    existing = {"theme": "dark", "mcpServers": {"filesystem": {"command": "npx", "args": ["x"]}}}
    new, action = merge_config(existing, ENTRY)
    assert action == "added"
    assert new["theme"] == "dark" and new["mcpServers"]["filesystem"] == existing["mcpServers"]["filesystem"]
    assert new["mcpServers"]["arcatax"] == ENTRY
    assert "arcatax" not in existing["mcpServers"]          # input not mutated


def test_merge_from_empty_unchanged_and_updated():
    assert merge_config(None, ENTRY)[1] == "added"
    assert merge_config({"mcpServers": {"arcatax": ENTRY}}, ENTRY)[1] == "unchanged"
    assert merge_config({"mcpServers": {"arcatax": {"command": "old"}}}, ENTRY)[1] == "updated"


def test_merge_rejects_malformed_shapes():
    with pytest.raises(SetupError):
        merge_config({"mcpServers": []}, ENTRY)


def test_run_end_to_end_with_backup_and_uninstall(tmp_path):
    cfg = tmp_path / "Claude" / "claude_desktop_config.json"
    cfg.parent.mkdir()
    original = {"mcpServers": {"other": {"command": "node"}}}
    cfg.write_text(json.dumps(original))
    data = tmp_path / "ArcaTax"
    msgs: list[str] = []

    assert run(cfg, data, out=msgs.append) == 0
    written = json.loads(cfg.read_text())
    assert set(written["mcpServers"]) == {"other", "arcatax"}
    assert written["mcpServers"]["arcatax"]["env"]["ARCATAX_HOME"] == str(data.resolve())
    backups = list(cfg.parent.glob("*.arcatax-backup-*"))
    assert len(backups) == 1 and json.loads(backups[0].read_text()) == original
    assert data.is_dir()

    run(cfg, data, out=msgs.append)                       # idempotent: no second backup
    assert len(list(cfg.parent.glob("*.arcatax-backup-*"))) == 1

    assert run(cfg, data, uninstall=True, out=msgs.append) == 0
    assert json.loads(cfg.read_text()) == original
    assert data.is_dir()                                  # user data is never deleted


def test_dry_run_writes_nothing(tmp_path):
    cfg = tmp_path / "c" / "claude_desktop_config.json"
    run(cfg, tmp_path / "d", dry_run=True, out=lambda *_: None)
    assert not cfg.exists() and not (tmp_path / "d").exists()


def test_invalid_json_is_never_overwritten(tmp_path):
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text("{ not json")
    with pytest.raises(SetupError):
        run(cfg, tmp_path / "d", out=lambda *_: None)
    assert cfg.read_text() == "{ not json"


def test_missing_claude_install_gives_friendly_error(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "config_path_candidates",
                        lambda *a, **k: [tmp_path / "nope" / "claude_desktop_config.json"])
    with pytest.raises(SetupError, match="does not seem to be installed"):
        find_config_path()
