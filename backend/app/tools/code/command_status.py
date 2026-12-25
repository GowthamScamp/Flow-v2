"""command_status: how a background command is doing, or stop it."""

from __future__ import annotations

from typing import Any, ClassVar

from ..base import Tool, ToolContext, ToolResult
from .masking import hide_secret_values

#: What a look at it returns: the end, where a server says what it is doing.
_SHOWN_CHARS = 4_000


class CommandStatusTool(Tool):
    name = "command_status"
    description = (
        "See how a command started with background=true is doing, with its latest "
        "output. stop=true ends it."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "id": {"type": "string", "description": "The id it was started with."},
            "stop": {"type": "boolean", "description": "End the command."},
        },
        "required": ["id"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        command_id = str(args["id"]).strip()
        item = ctx.background.get(command_id)
        if item is None:
            known = ", ".join(ctx.background.known_ids()) or "none yet"
            return ToolResult.failure(
                f"no background command called {command_id!r}. Started so far: {known}."
            )
        stopped = bool(args.get("stop")) and await ctx.background.stop(command_id)
        if stopped:
            state = "stopped"
        elif item.running:
            state = "still running"
        elif item.timed_out:
            state = "ended: it reached its time limit"
        elif item.exit_code is None:
            state = "stopped"
        else:
            state = f"ended with exit code {item.exit_code}"
        output = await hide_secret_values(item.output.value(), ctx.workspace_dir)
        output = output.strip()
        if len(output) > _SHOWN_CHARS:
            output = f"[earlier output left out]\n{output[-_SHOWN_CHARS:]}"
        return ToolResult.success(
            f"{command_id} ({item.command}) {state}\n{output or '(no output yet)'}"
        )


__all__ = ["CommandStatusTool"]
