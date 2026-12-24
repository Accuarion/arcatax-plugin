"""Launch the real server as a subprocess over stdio, exactly as a client would."""

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

REPO = Path(__file__).resolve().parents[1]

EXPECTED_TOOLS = {
    "get_return_status", "update_filing_profile", "upsert_w2", "upsert_1099", "upsert_schedule_c",
    "upsert_k1_1120s", "upsert_schedule_e", "update_other_inputs", "remove_document",
    "calculate_1040_return", "export_filing_packet", "purge_all_data", "get_filing_guide",
    "set_intake_folder", "scan_intake_folder", "extract_document", "confirm_extraction", "discard_pending",
    "list_k1_handoffs", "stage_k1_handoff", "confirm_k1_handoff", "upsert_k1_1065", "upsert_k1_1041", "upsert_schedule_f",
    "get_checklist", "update_checklist", "read_prior_year_return", "confirm_prior_year",
    "list_state_returns", "update_state_inputs", "calculate_state_return", "draft_feedback",
}


def _env(home: Path, plugin_root: Path | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("ARCATAX_HOME", "CLAUDE_PLUGIN_ROOT")}
    env.update(HOME=str(home), USERPROFILE=str(home))
    if plugin_root:
        env["CLAUDE_PLUGIN_ROOT"] = str(plugin_root)
    return env


async def _handshake(command: str, args: list[str], env: dict[str, str]):
    params = StdioServerParameters(command=command, args=args, env=env)
    async with stdio_client(params) as (r, w):
        async with ClientSession(r, w) as session:
            await asyncio.wait_for(session.initialize(), 240)
            tools = {t.name for t in (await session.list_tools()).tools}
            prompts = {p.name for p in (await session.list_prompts()).prompts}
            status = await session.call_tool("get_return_status", {})
            payload = json.loads(status.content[0].text)
            return tools, prompts, payload


def _tree(p: Path) -> dict[str, object]:
    """Paths and mtimes under ``p`` (empty if absent)."""
    if not p.exists():
        return {}
    return {str(f): (f.stat().st_mtime_ns if f.is_file() else "dir") for f in [p, *p.rglob("*")]}


def _assert_home(payload: dict, home: Path, plugin_root: Path | None, plugin_data_before: dict | None = None):
    loc = payload["data_location"]
    assert loc["data_dir"] == "~/ArcaTax"
    assert loc["inside_plugin_folder"] is False and loc["writable"] is True
    assert (home / "ArcaTax" / ".arcatax-home").exists()
    if plugin_root:
        # The plugin folder may legitimately hold someone's data already (a checkout at ~/ArcaTax); what matters
        # is that the server did not create or change anything there.
        assert _tree(plugin_root / "user_data") == (plugin_data_before or {})


def test_stdio_handshake_lists_tools_and_data_lives_in_home(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    before = _tree(REPO / "user_data")
    tools, prompts, payload = asyncio.run(
        _handshake(sys.executable, ["-m", "arcatax.mcp_server"], _env(home, REPO)))
    assert tools == EXPECTED_TOOLS               # exact: no tool appears or disappears unnoticed
    assert "tax_interview" in prompts
    _assert_home(payload, home, REPO, before)


def test_arcatax_home_inside_plugin_folder_is_ignored(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    env = _env(home, REPO)
    env["ARCATAX_HOME"] = str(REPO / "oops")          # the dangerous misconfiguration
    before = _tree(REPO / "user_data")
    _, _, payload = asyncio.run(_handshake(sys.executable, ["-m", "arcatax.mcp_server"], env))
    assert payload["data_location"]["chosen_by"] == "default-overrode-plugin-folder"
    _assert_home(payload, home, REPO, before)
    assert not (REPO / "oops").exists()


def _installed_plugin(tmp_path: Path) -> tuple[Path, str, list[str]]:
    """A copy of plugin/ on its own, as a user gets it, and the exact command its manifest uses."""
    root = tmp_path / "installed" / "arcatax"
    shutil.copytree(REPO / "plugin", root, ignore=shutil.ignore_patterns("__pycache__", ".venv"))
    server = json.loads((root / ".claude-plugin" / "plugin.json").read_text())["mcpServers"]["arcatax"]
    return root, server["command"], [a.replace("${CLAUDE_PLUGIN_ROOT}", str(root)) for a in server["args"]]


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not installed")
@pytest.mark.parametrize("client_sets_root", [True, False])
def test_installed_plugin_starts_and_keeps_data_and_itself_clean(tmp_path, client_sets_root):
    home = tmp_path / "home"
    home.mkdir()
    root, command, args = _installed_plugin(tmp_path)
    env = _env(home, root if client_sets_root else None)
    env["UV_CACHE_DIR"] = str(tmp_path / "uvcache")
    before = _tree(root)
    tools, prompts, payload = asyncio.run(_handshake(command, args, env))
    assert tools == EXPECTED_TOOLS and "tax_interview" in prompts
    _assert_home(payload, home, root)
    assert _tree(root) == before                  # nothing written into the plugin folder, data or otherwise
