"""Publish MCP tool input schemas without ``$ref`` / ``$defs``.

Pydantic emits nested models and enums as ``{"$ref": "#/$defs/X"}``. Some MCP clients do not resolve those refs and
then send the wrong shape (for example ``filing_status`` as an object). This module inlines every definition so each
tool's published schema is self-contained. Only the *published* schema changes; argument validation still runs
through the original Pydantic models.
"""

from __future__ import annotations

import copy
from typing import Any

_NULL = {"type": "null"}


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``schema`` with every local ``$ref`` replaced by its definition and ``$defs`` removed.

    Also drops OpenAPI-style ``discriminator`` blocks (their ``mapping`` values are ref strings; the ``const``
    on each branch already tells them apart), and collapses ``anyOf: [X, {"type": "null"}]`` with a ``null``
    default into plain ``X`` (leaving the field out means "not given"), so for example ``filing_status`` is
    published as ``{"type": "string", "enum": [...]}``.
    """
    defs = schema.get("$defs", {})

    def resolve(node: Any, stack: tuple[str, ...]) -> Any:
        if isinstance(node, list):
            return [resolve(n, stack) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            if not ref.startswith("#/$defs/"):
                raise ValueError(f"unsupported $ref {ref!r}")
            name = ref.removeprefix("#/$defs/")
            if name in stack:
                raise ValueError(f"recursive schema definition {name!r} cannot be inlined")
            merged = {**copy.deepcopy(defs[name]), **{k: v for k, v in node.items() if k != "$ref"}}
            return resolve(merged, stack + (name,))
        out = {k: resolve(v, stack) for k, v in node.items() if k not in ("$defs", "discriminator")}
        any_of = out.get("anyOf")
        if (isinstance(any_of, list) and len(any_of) == 2 and _NULL in any_of
                and "default" in out and out["default"] is None):
            (inner,) = [s for s in any_of if s != _NULL]
            out.pop("anyOf")
            out.pop("default")
            out = {**inner, **out}
        return out

    return resolve(schema, ())


def inline_all_tool_schemas(mcp: Any) -> None:
    """Rewrite the published input schema of every tool registered on a FastMCP server, and keep rejected values (which
    may be an SSN or address) out of validation errors."""
    for tool in mcp._tool_manager.list_tools():   # mcp<2; guarded by tests/test_tool_schemas.py
        tool.parameters = inline_refs(tool.parameters)
        args = tool.fn_metadata.arg_model
        args.model_config["hide_input_in_errors"] = True
        args.model_rebuild(force=True)
