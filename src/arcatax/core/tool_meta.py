"""Titles and behaviour hints published with every MCP tool, so a client can say what a tool does before it runs.

The hints follow the MCP definitions strictly: a tool that can replace or remove something the user saved is
``destructive`` even though ArcaTax keeps snapshots; a tool that only adds, or only writes its own index, is not.
"""

from __future__ import annotations

from typing import Any

from mcp.types import ToolAnnotations


def _meta(title: str, read_only: bool, destructive: bool, idempotent: bool, open_world: bool = False) -> dict[str, Any]:
    return {"title": title, "annotations": ToolAnnotations(
        title=title, readOnlyHint=read_only, destructiveHint=destructive, idempotentHint=idempotent,
        openWorldHint=open_world)}


def reads(title: str) -> dict[str, Any]:
    """Reads or computes from saved data; changes none of it."""
    return _meta(title, read_only=True, destructive=False, idempotent=True)


def adds(title: str) -> dict[str, Any]:
    """Writes something new (an index, a pending item, a setting) without replacing or removing return data."""
    return _meta(title, read_only=False, destructive=False, idempotent=True)


def replaces(title: str, idempotent: bool = True, open_world: bool = False) -> dict[str, Any]:
    """Can overwrite or delete something already saved. ``open_world``: can reach the internet."""
    return _meta(title, read_only=False, destructive=True, idempotent=idempotent, open_world=open_world)
