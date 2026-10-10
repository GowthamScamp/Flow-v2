"""A scripted model for driving the research pipeline in WebSocket tests.

The pipeline calls one model in several roles -- router, planner, workers,
reflector, writer, judge -- some of them concurrently, so a fixed sequence of
turns cannot drive it. This fake answers by role instead: a single
sub-question, a worker that runs ``worker_steps`` in order (one list of tool
calls per model turn) and then reports, and a short cited report.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)


class ScriptedResearchModel:
    def __init__(
        self,
        worker_steps: list[list[ToolCall]] | None = None,
        *,
        report: str = "## Key findings\n- Found it [1].\n",
        route: str = "research",
    ) -> None:
        self.worker_steps = worker_steps or []
        self.report = report
        self.route = route

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        steps_done = sum(
            1 for message in request.messages if message.role == "assistant"
        )
        calls: list[ToolCall] = []
        if "decide how a research assistant" in system:
            text = json.dumps({"mode": self.route})
        elif "plan a research investigation" in system:
            text = json.dumps({"brief": "Brief.", "sub_questions": ["The question?"]})
        elif "You are a research worker" in system:
            if steps_done < len(self.worker_steps):
                calls = self.worker_steps[steps_done]
            text = "Done."
        elif "review evidence" in system:
            text = json.dumps({"saturated": True, "gaps": []})
        elif "write a research report" in system:
            text = self.report
        elif "check whether quoted evidence supports" in system:
            text = json.dumps({"verdicts": []})
        else:
            text = "Research complete."
        if calls:
            yield StreamDone(
                result=CompletionResult(
                    message=ChatMessage(role="assistant", tool_calls=calls),
                    stop_reason="tool_calls",
                )
            )
            return
        yield StreamTextDelta(delta=text)
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(role="assistant", content=text),
                stop_reason="end_turn",
            )
        )
