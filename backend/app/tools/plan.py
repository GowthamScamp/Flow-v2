"""
plan — the agent publishes (or updates) its working checklist.

Both modes register this. The model calls it with the full ordered list of steps
and which one it's currently on; we store the result in the shared ``PlanStore``
and the loop turns the change into a ``PlanEvent`` the UI renders as a live,
ticking checklist. It's a no-side-effect tool — it only records intent — so it's
always safe to run and never needs approval.
"""

from __future__ import annotations

from typing import Any, ClassVar, Literal, cast

from ..agent.events import PlanStep
from .base import Tool, ToolContext, ToolResult

_VALID_STATUS = {"pending", "active", "done"}


class PlanTool(Tool):
    name = "plan"
    # The name agents trained on other tools reach for first.
    aliases = ("todo",)
    description = (
        "Publish or update your working plan as an ordered checklist. Call this "
        "early with the steps you intend to take, then call it again to mark steps "
        "done and the next one active as you progress. Pass the FULL list every "
        "time (it replaces the previous plan)."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "steps": {
                "type": "array",
                "description": "The full ordered list of plan steps.",
                "items": {
                    "type": "object",
                    "properties": {
                        "text": {
                            "type": "string",
                            "description": "What this step accomplishes.",
                        },
                        "status": {
                            "type": "string",
                            "enum": ["pending", "active", "done"],
                            "description": "Step state; default pending.",
                        },
                    },
                    "required": ["text"],
                },
            }
        },
        "required": ["steps"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.plan is None:
            return ToolResult.failure("no plan store is configured for this session.")

        raw = args.get("steps")
        if not isinstance(raw, list) or not raw:
            return ToolResult.failure(
                "steps must be a non-empty array of {text, status?} objects."
            )

        steps: list[PlanStep] = []
        for i, item in enumerate(raw):
            if not isinstance(item, dict) or "text" not in item:
                return ToolResult.failure(
                    f"step {i} must be an object with a 'text' field."
                )
            status = str(item.get("status", "pending"))
            if status not in _VALID_STATUS:
                return ToolResult.failure(
                    f"step {i} has invalid status {status!r}; use pending|active|done."
                )
            validated_status = cast(Literal["pending", "active", "done"], status)
            steps.append(PlanStep(text=str(item["text"]), status=validated_status))

        ctx.plan.set(steps)
        done = sum(1 for s in steps if s.status == "done")
        return ToolResult.success(f"Plan updated: {len(steps)} steps, {done} done.")
