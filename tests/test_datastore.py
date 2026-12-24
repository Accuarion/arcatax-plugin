import json
from decimal import Decimal as D
from pathlib import Path

import pytest

from arcatax import datastore, mcp_server as m
from arcatax.paths import resolve_home
from arcatax.schema import W2Document, load_state, save_state


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    return tmp_path / "ArcaTax"


def test_home_never_inside_plugin_root(tmp_path, monkeypatch):
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(plugin))
    monkeypatch.setenv("ARCATAX_HOME", str(plugin / "data"))
    monkeypatch.setattr("arcatax.paths._checkout_root", lambda: None)   # as in a wheel/uvx install
    root, source = resolve_home()
    assert root == Path.home() / "ArcaTax" and source == "default-overrode-plugin-folder"


def test_snapshot_is_rate_limited_and_pruned(home):
    m.update_filing_profile(filing_status="single")
    m.upsert_w2(W2Document(employer_name="A", box1_wages=D(1)))
    backups = sorted((home / "user_data" / "backups").glob("*.json"))
    assert len(backups) == 1                      # second save within 5 min does not add another
    # force old snapshots and confirm pruning keeps 10
    bdir = home / "user_data" / "backups"
    for i in range(15):
        (bdir / f"return_2000010{i % 10}-00000{i:02d}-000000.json").write_text("{}")
    s = load_state()
    datastore.SNAPSHOT_MIN_INTERVAL_S = 0
    try:
        save_state(s)
    finally:
        datastore.SNAPSHOT_MIN_INTERVAL_S = 300
    assert len(list(bdir.glob("*.json"))) == datastore.SNAPSHOT_KEEP


def test_purge_requires_exact_phrase_and_deletes_everything(home):
    m.update_filing_profile(filing_status="single")
    (home / "user_data" / "pending").mkdir()
    (home / "user_data" / "pending" / "x.json").write_text("{}")
    (home / "returns").mkdir()
    (home / "returns" / "2026_return.txf").write_text("x")
    (home / "tax_docs").mkdir()
    (home / "tax_docs" / "keep.pdf").write_text("original")

    for wrong in ("", "yes", "delete all arcatax data", "DELETE ALL ARCATAX DATA "):
        out = m.purge_all_data(wrong)
        assert out["deleted"] is False and out["preview"]["return_and_pending_and_snapshots_files"] >= 2
    assert (home / "user_data" / "return_2026.json").exists()

    out = m.purge_all_data("DELETE ALL ARCATAX DATA")
    assert out["deleted"] is True
    assert not (home / "user_data").exists() and not (home / "returns").exists()
    assert (home / "tax_docs" / "keep.pdf").read_text() == "original"     # originals untouched
    assert json.dumps(out).count("tax_docs") >= 1                          # and the user is told so


def test_marker_ids_never_look_like_identifiers():
    from arcatax.privacy import looks_sensitive
    for _ in range(2000):
        mid = datastore.new_marker_id()
        assert not looks_sensitive(mid) and not any(ch.isdigit() for ch in mid)
