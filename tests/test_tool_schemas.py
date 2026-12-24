"""Published tool schemas must be self-contained (no $ref/$defs), and the plain-JSON call shape must work."""
import asyncio
import json

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from arcatax import mcp_server as m
from arcatax.schema import load_state
from arcatax.tool_schema import inline_refs


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("ARCATAX_HOME", str(tmp_path / "ArcaTax"))
    monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
    return tmp_path / "ArcaTax"


async def _with_client(fn):
    async with create_connected_server_and_client_session(m.mcp._mcp_server) as client:
        return await fn(client)


def _tools():
    return asyncio.run(_with_client(lambda c: c.list_tools())).tools


def test_no_tool_schema_contains_ref_or_defs():
    tools = _tools()
    assert len(tools) >= 18
    offenders = [t.name for t in tools if "$ref" in json.dumps(t.inputSchema) or "$defs" in json.dumps(t.inputSchema)]
    assert offenders == []


def test_filing_status_is_a_plain_string_enum():
    schema = {t.name: t.inputSchema for t in _tools()}["update_filing_profile"]
    fs = schema["properties"]["filing_status"]
    assert fs["type"] == "string" and fs["enum"] == ["single", "mfj", "mfs", "hoh", "qss"]
    assert schema["properties"]["dependents"]["items"]["properties"]["birth_year"]["type"] == "integer"


def test_update_filing_profile_through_mcp_layer(home):
    args = {"filing_status": "single", "taxpayer_birth_year": 1985, "dependents": []}
    result = asyncio.run(_with_client(lambda c: c.call_tool("update_filing_profile", args)))
    assert not result.isError, result.content
    p = load_state().profile
    assert p.filing_status.value == "single" and p.taxpayer_birth_year == 1985 and p.dependents == []


def test_inline_refs_rejects_recursion():
    with pytest.raises(ValueError, match="recursive"):
        inline_refs({"$defs": {"N": {"properties": {"next": {"$ref": "#/$defs/N"}}}}, "$ref": "#/$defs/N"})


def test_every_tool_on_both_servers_has_a_title_and_behaviour_hints():
    from arcatax.business import mcp_server as biz

    async def both():
        out = []
        for server in (m, biz):
            async with create_connected_server_and_client_session(server.mcp._mcp_server) as c:
                out += (await c.list_tools()).tools
        return out

    tools = {t.name: t for t in asyncio.run(both())}
    assert len(tools) == 50
    for t in tools.values():
        a = t.annotations
        assert t.title and a and a.title == t.title
        assert None not in (a.readOnlyHint, a.destructiveHint, a.idempotentHint, a.openWorldHint), t.name
        assert not (a.readOnlyHint and a.destructiveHint), t.name
    assert {n for n, t in tools.items() if t.annotations.openWorldHint} == {"export_filing_packet", "fill_business_forms"}
    assert {n for n, t in tools.items() if t.annotations.readOnlyHint} == {
        "get_return_status", "calculate_1040_return", "get_filing_guide", "list_k1_handoffs", "get_checklist",
        "get_business_status", "list_state_returns", "calculate_state_return", "calculate_1120s_return", "calculate_1065_return", "get_business_filing_guide",
        "draft_feedback"}
    for n in ("purge_all_data", "purge_business_data", "remove_document", "remove_shareholder"):
        assert tools[n].annotations.destructiveHint
