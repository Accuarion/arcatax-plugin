"""Test isolation: no test may read or write the real ArcaTax data home.

The source checkout can itself be the user's data home (for example when the repo lives at ~/ArcaTax, as on the
maintainer's Mac), so every test gets its own ARCATAX_HOME and HOME under its temp directory, and fails if the
data home it resolves to is anywhere else. A session-level guard also fails the run if anything under the
checkout's real data folders changed.
"""

from pathlib import Path

import pytest

from arcatax.paths import is_inside, resolve_home

REPO = Path(__file__).resolve().parents[1]
_REAL_DATA = [REPO / ".arcatax-home", REPO / "user_data", REPO / "returns"]


def _snapshot(paths):
    state = {}
    for p in paths:
        if p.is_file():
            state[str(p)] = p.stat().st_mtime_ns
        elif p.is_dir():
            state[str(p)] = "dir"
            for f in p.rglob("*"):
                state[str(f)] = f.stat().st_mtime_ns if f.is_file() else "dir"
    return state


@pytest.fixture(scope="session", autouse=True)
def _real_data_untouched():
    before = _snapshot(_REAL_DATA)
    yield
    after = _snapshot(_REAL_DATA)
    assert after == before, "a test created, changed or deleted files in the checkout's real ArcaTax data"


@pytest.fixture(autouse=True)
def _isolated_arcatax_home(tmp_path, monkeypatch):
    sandbox = tmp_path.resolve()
    monkeypatch.setenv("HOME", str(sandbox / "home"))
    monkeypatch.setenv("USERPROFILE", str(sandbox / "home"))
    monkeypatch.setenv("ARCATAX_HOME", str(sandbox / "arcatax_home"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    yield sandbox
    home, how = resolve_home()   # still under this test's own env changes
    if not is_inside(home.resolve(), sandbox):
        pytest.fail(f"test resolved its ArcaTax data home outside its temp dir: {home} (chosen by {how})")
