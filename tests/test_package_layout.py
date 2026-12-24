"""The shared-core refactor must not change behaviour: old module names are the moved modules themselves, the
package finds its bundled data from the new location, and the business folders are only defined, never created."""

import importlib
import os
import subprocess
import sys

import pytest

from arcatax.core import paths

SRC = str(paths._SOURCE_ROOT / "src")

MOVED = {
    "paths": "core", "privacy": "core", "datastore": "core", "pdf_filler": "core", "tool_schema": "core",
    "engine": "personal", "schema": "personal", "filing_guide": "personal", "txf_exporter": "personal",
    "intake": "personal", "mcp_server": "personal",
}


@pytest.mark.parametrize("name,pkg", sorted(MOVED.items()))
def test_old_module_name_is_the_moved_module(name, pkg):
    assert importlib.import_module(f"arcatax.{name}") is importlib.import_module(f"arcatax.{pkg}.{name}")


def test_patching_through_old_name_reaches_the_real_module(monkeypatch):
    from arcatax import pdf_filler as old
    from arcatax.core import pdf_filler as new
    monkeypatch.setattr(old, "bundled_form", lambda year: None)
    assert new.bundled_form(2026) is None


def test_source_checkout_paths_point_at_repo_root():
    root = paths._checkout_root()
    assert root is not None and (root / "pyproject.toml").is_file()
    assert paths.rules_path(2026) == root / "rules" / "2026" / "federal_1040.yaml"
    assert paths.field_map_path(2026).name == "f1040_field_map.json"
    assert paths.bundled_forms_dir() == root / "forms"
    assert paths.skill_text()


def test_business_folders_are_defined_under_the_data_root_but_not_created():
    root = paths.project_root()
    for fn, leaf in [(paths.business_data_dir, "business_data"), (paths.business_returns_dir, "business_returns"),
                     (paths.business_docs_dir, "business_docs")]:
        d = fn()
        assert d == root / leaf
        assert not d.exists()


def test_python_dash_m_old_server_name_still_starts(tmp_path):
    """Claude Desktop configs written by arcatax-setup run ``python -m arcatax.mcp_server``."""
    code = "import runpy, arcatax.personal.mcp_server as m; m.main = lambda: print('started'); " \
           "runpy.run_module('arcatax.mcp_server', run_name='__main__')"
    env = {**os.environ, "PYTHONPATH": SRC + os.pathsep + os.environ.get("PYTHONPATH", "")}
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60, env=env)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "started"
