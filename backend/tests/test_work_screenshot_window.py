"""Work sends the model only the newest screenshots (B-210).

Computer use, Flow's browser and connected apps can return a screenshot with
almost every step. ``ImageWindow`` (app/harness/images.py) keeps the newest one
for a model with a small context window and three for any other, and notes
where each older one was; the history keeps them all. Work's loop applies it
whenever a group whose tools return screenshots is offered.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any, ClassVar

import pytest

from app.agent.budget import Budget
from app.agent.content import ImagePart, TextPart
from app.agent.events import ChatMessage, ToolCall
from app.agent.factory import build_general_loop
from app.harness.images import OMITTED
from app.llm.base import CompletionRequest, StreamEvent
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.base import Tool, ToolContext, ToolResult


class _Recording(MockLLMClient):
    """The scripted model, keeping every request it was sent."""

    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


class _Shot(Tool):
    """Stands in for computer_look or browser_look with a screenshot."""

    name = "shot"
    description = "Take a screenshot."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        n = int(args["n"])
        return replace(ToolResult.success(f"Screen {n}."), images=(f"img{n}",))


def _images(messages: list[ChatMessage]) -> list[str]:
    return [
        part.path
        for message in messages
        if isinstance(message.content, list)
        for part in message.content
        if isinstance(part, ImagePart)
    ]


def _omitted(messages: list[ChatMessage]) -> int:
    return sum(
        1
        for message in messages
        if isinstance(message.content, list)
        for part in message.content
        if isinstance(part, TextPart) and part.text == OMITTED
    )


def _app(source: str) -> dict[str, Any]:
    if source == "computer":
        from app.computer.driver import CuaDesktop

        return {"desktop": CuaDesktop()}
    from app.browser.edge import EdgeBrowser

    return {"browser": EdgeBrowser()}


async def _five_screenshots(
    window: int, apps: dict[str, Any]
) -> tuple[_Recording, list[ChatMessage]]:
    turns = [
        MockTurn(
            tool_calls=[ToolCall(id=str(n), name="shot", arguments=f'{{"n": {n}}}')]
        )
        for n in range(1, 6)
    ]
    llm = _Recording([*turns, MockTurn(text="Done.")])
    loop = build_general_loop(llm=llm, budget=Budget(max_tokens=window), **apps)
    loop._tools.register(_Shot())
    async for _ in loop.run_turn("Look five times."):
        pass
    return llm, loop.history


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["computer", "browser"])
@pytest.mark.parametrize(("window", "kept"), [(24_000, 1), (128_000, 3)])
async def test_only_the_newest_screenshots_reach_the_model(
    source: str, window: int, kept: int
) -> None:
    llm, history = await _five_screenshots(window, _app(source))

    last = llm.requests[-1]
    newest = [f"attachment:img{n}" for n in range(6 - kept, 6)]
    assert _images(last.messages) == newest
    assert _omitted(last.messages) == 5 - kept
    # The history the transcript shows keeps every screenshot.
    assert len(_images(history)) == 5
    assert _omitted(history) == 0
