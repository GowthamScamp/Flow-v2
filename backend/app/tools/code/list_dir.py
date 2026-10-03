"""list_dir — list a directory's entries, jailed to the workspace."""

from __future__ import annotations

from typing import Any, ClassVar

from ...sandbox.jail import JailError, resolve_in_jail
from ..base import Tool, ToolContext, ToolResult


class ListDirTool(Tool):
    name = "list_dir"
    description = (
        "List the entries of a directory in the "
        "workspace (directories marked with a "
        "trailing /)."
    )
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

        entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        if not entries:
            return ToolResult.success("(empty directory)")
        lines = [f"{e.name}/" if e.is_dir() else e.name for e in entries]
        return ToolResult.success("\n".join(lines))
