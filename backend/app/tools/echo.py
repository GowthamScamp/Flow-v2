"""
The Phase 1 dummy tool. It just echoes its input back — enough to prove the loop
does a real tool round trip (model asks → tool runs → observation returns → model
finishes) without needing a model, a sandbox, or the network.
"""

from __future__ import annotations

from typing import Any, ClassVar

from .base import Tool, ToolContext, ToolResult


class EchoTool(Tool):
    name = "echo"
    description = (
        "Echo the given text back. A trivial tool used to exercise the agent loop."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "description": "The text to echo back."},
        },
        "required": ["text"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success(str(args["text"]))
