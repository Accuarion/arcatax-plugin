"""plugin/ is what the Claude directory ships: self-contained and started from a lockfile.
Rules: https://claude.com/docs/plugins/pre-submission-checklist (read 2026-12-19)."""

import asyncio
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "plugin"
MANIFEST = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())


def _shipped() -> list[Path]:
    return [f for f in PLUGIN.rglob("*") if f.is_file() and "__pycache__" not in f.parts]


def test_generated_copies_match_the_source():
    out = subprocess.run([sys.executable, str(REPO / "scripts" / "build_plugin.py"), "--check"],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + "\nRun: python scripts/build_plugin.py"


def test_manifest_names_the_three_returns_and_never_claims_to_efile():
    text = json.dumps(MANIFEST).lower()
    for part in ("form 1040", "form 1120-s", "form 1065", "does not e-file"):
        assert part in text
    assert MANIFEST["skills"] == ["./skills/tax-interview", "./skills/business-interview",
                                  "./skills/setup"]
    assert not (REPO / ".claude-plugin" / "plugin.json").exists()          # one plugin in this repository


def test_servers_start_with_uv_run_from_the_lockfile():
    root = "${CLAUDE_PLUGIN_ROOT}"
    args = ["run", "--directory", root, "--project", root, "--frozen", "--isolated", "--no-dev", "--no-build",
            "--no-config", "--no-python-downloads", root + "/server.py"]
    assert MANIFEST["mcpServers"] == {"arcatax": {"command": "uv", "args": args},
                                      "arcatax-business": {"command": "uv", "args": [*args, "business"]}}


@pytest.mark.parametrize("args, tool", [([], "calculate_1040_return"), (["business"], "calculate_1065_return")])
def test_the_shipped_folder_runs_on_its_own(tmp_path, args, tool):
    async def names():
        env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "ARCATAX_HOME": str(tmp_path / "data")}
        params = StdioServerParameters(command=sys.executable, args=[str(PLUGIN / "server.py"), *args], env=env, cwd=tmp_path)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()
            return {t.name for t in (await session.list_tools()).tools}
    assert tool in asyncio.run(names())


def test_business_rules_and_field_maps_are_shipped():
    folder = PLUGIN / "src" / "arcatax" / "_bundled_rules" / "2026" / "business"
    assert {f.name for f in folder.iterdir()} == {"form_1120s.yaml", "form_1065.yaml", "pdf_fields_1120s.json",
                                                  "pdf_fields_1065.json"}


def test_dependencies_are_plain_and_every_locked_package_has_a_pypi_wheel():
    project = tomllib.loads((PLUGIN / "pyproject.toml").read_text())
    assert set(project) == {"project"} and "dynamic" not in project["project"]
    assert not [d for d in project["project"]["dependencies"] if "@" in d or "/" in d]
    lock = tomllib.loads((PLUGIN / "uv.lock").read_text())
    assert set(lock["requires-python"].replace(" ", "").split(",")) == set(project["project"]["requires-python"].split(","))
    for p in lock["package"]:
        if p["source"] != {"virtual": "."}:
            assert p["source"] == {"registry": "https://pypi.org/simple"} and p.get("wheels"), p["name"]


def test_same_dependencies_and_version_as_the_package():
    ours = tomllib.loads((REPO / "pyproject.toml").read_text())["project"]
    theirs = tomllib.loads((PLUGIN / "pyproject.toml").read_text())["project"]
    assert [d.replace("mcp[cli]", "mcp") for d in ours["dependencies"]] == theirs["dependencies"]
    assert ours["version"] == theirs["version"] == MANIFEST["version"]


def test_files_stay_inside_the_directory_limits():
    files = _shipped()
    assert len(files) <= 512
    for f in files:
        if f.suffix != ".png":
            assert f.stat().st_size < 256 * 1024, f.name
            f.read_text(encoding="utf-8")                  # text only: no PDF or other binary
    names = {f.name for f in files}
    assert not names & {".python-version", "requirements.txt", "setup.py", "Dockerfile", "uv.toml", ".DS_Store"}
    assert "# /// script" not in (PLUGIN / "server.py").read_text()
    assert len((PLUGIN / "README.md").read_text().split()) >= 40
