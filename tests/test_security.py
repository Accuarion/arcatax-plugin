"""Ids and paths that come from the model, and paths that go back to it."""

from pathlib import Path

import pytest

from arcatax.core.datastore import hide_home
from arcatax.personal import intake


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("bad", ["../../../victim", "../intake_config", "a/b", "", "."])
def test_a_document_id_cannot_leave_the_pending_folder(home, bad):
    victim = home / "victim.json"
    victim.write_text('{"keep": true}')
    intake.save_pending("dabc", {"form": "W-2"})          # makes the pending folder
    assert intake.discard(bad) == {"ok": True, "discarded": False}
    assert intake.load_pending(bad) is None
    with pytest.raises(ValueError):
        intake.save_pending(bad, {})
    assert victim.exists()


def test_an_absolute_path_is_not_an_id(home):
    victim = home / "victim.json"
    victim.write_text("{}")
    assert intake.discard(str(victim.with_suffix("")))["discarded"] is False
    assert victim.exists()


@pytest.mark.parametrize("name", [".ssh", ".SSH", "Library", "library", "APPDATA"])
def test_protected_folders_are_refused_in_any_case(home, name):
    (home / name).mkdir()
    assert intake.set_folder(str(home / name))["reason_code"] == "folder_not_allowed"


def test_home_folder_is_not_sent_back(home):
    out = hide_home({"files": [str(home / "ArcaTax" / "returns" / "x.pdf")], "error": f"OSError: '{home}/a'", "n": 1})
    assert str(home) not in str(out)
    assert Path(out["files"][0]).parts[0] == "~" and out["n"] == 1
