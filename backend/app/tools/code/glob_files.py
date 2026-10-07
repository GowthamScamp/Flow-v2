"""glob — list workspace files whose paths match a pattern. Read-only."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, ClassVar

import pathspec

from ...sandbox.jail import JailError, resolve_in_jail
from ..base import Tool, ToolContext, ToolResult
from .workspace_files import iter_workspace_files

_MAX_RESULTS = 500


class GlobTool(Tool):
    name = "glob"
    description = (
        "List workspace files whose path matches a glob pattern, e.g. '**/*.py' or "
        "'src/**/test_*.ts'. Honours .gitignore. Faster than list_dir for finding "
        "files by name. Read-only."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "pattern": {
                "type": "string",
                "minLength": 1,
                "maxLength": 500,
                "description": "Glob under the search folder; '**' spans folders.",
            },
            "path": {
                "type": "string",
                "maxLength": 2_000,
                "description": "Folder to search under (optional; default the root).",
            },
        },
        "required": ["pattern"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        pattern = str(args["pattern"]).strip()
        folder = str(args.get("path") or ".")
        try:
            spec = pathspec.PathSpec.from_lines("gitignore", [pattern])
        except ValueError as exc:
            return ToolResult.failure(f"invalid glob pattern: {exc}")

        def run() -> ToolResult:
            root = resolve_in_jail(ctx.workspace_dir or ".", folder)
            if not root.is_dir():
                return ToolResult.failure(f"folder not found: {folder}")
            workspace = Path(ctx.workspace_dir or ".").resolve()
            found: list[str] = []
            for file in iter_workspace_files(root, workspace):
                relative = file.relative_to(root).as_posix()
                if spec.match_file(relative):
                    found.append(file.relative_to(workspace).as_posix())
                    if len(found) > _MAX_RESULTS:
                        break
            if not found:
                return ToolResult.success("(no files match)")
            more = len(found) > _MAX_RESULTS
            listing = "\n".join(sorted(found[:_MAX_RESULTS]))
            return ToolResult.success(
                listing
                + (
                    f"\n[more than {_MAX_RESULTS} matches; narrow the pattern]"
                    if more
                    else ""
                )
            )

        try:
            return await asyncio.to_thread(run)
        except JailError as exc:
            return ToolResult.failure(str(exc))
