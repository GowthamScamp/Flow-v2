"""list_dir — list a directory's entries, jailed to the workspace."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

from ...sandbox.jail import JailError, resolve_in_jail
from ..base import Tool, ToolContext, ToolResult

#: More than this says little, and crowds out what the model was doing.
_MAX_ENTRIES = 1_000


def _entries(path: Path) -> list[str]:
    found = sorted(
        (not entry.is_dir(), entry.name.lower(), entry.name) for entry in path.iterdir()
    )
    return [name if is_file else f"{name}/" for is_file, _, name in found]


class ListDirTool(Tool):
    name = "list_dir"
    description = "List a workspace directory; directories end in /."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": (
                    "Directory path relative to the "
                    "workspace root. Defaults to the root."
                ),
            },
        },
        "required": [],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        rel = str(args.get("path") or ".")
        try:
            path = resolve_in_jail(ctx.workspace_dir or ".", rel)
        except JailError as exc:
            return ToolResult.failure(str(exc))
        if not path.exists():
            return ToolResult.failure(f"directory not found: {rel}")
        if not path.is_dir():
            return ToolResult.failure(f"{rel} is not a directory.")

        try:
            lines = await asyncio.to_thread(_entries, path)
        except OSError as exc:
            return ToolResult.failure(f"could not list {rel}: {exc.strerror or exc}")
        if not lines:
            return ToolResult.success("(empty directory)")
        more = len(lines) - _MAX_ENTRIES
        listing = "\n".join(lines[:_MAX_ENTRIES])
        if more > 0:
            listing += f"\n[{more:,} more entries; use glob to find one by name]"
        return ToolResult.success(listing)
