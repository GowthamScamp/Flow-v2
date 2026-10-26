"""The harness recovers from what small models do (B-123 - B-127).

Each test replays one failure through a scripted model: a call repeated
unchanged, an answer cut off by the output limit, an empty reply, arguments
wrapped wrongly, a tool name misspelled, and a research worker that crashes.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, ClassVar

import pytest

from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StopReason,
    StreamDone,
    StreamReasoningDelta,
    StreamTextDelta,
)
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry
from tests.test_research_pipeline import RoleModel, _collect, _pipeline, _research


class _Scripted:
    """Answers each request with the next scripted result, and keeps them."""

    name = "scripted"

    def __init__(self, results: list[CompletionResult]) -> None:
        self.results = list(results)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        yield StreamDone(self.results.pop(0))


def _answer(text: str | None, stop: StopReason = "end_turn") -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(role="assistant", content=text), stop_reason=stop
    )


def _call(call_id: str, name: str, arguments: str) -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(
            role="assistant", tool_calls=[ToolCall(call_id, name, arguments)]
        ),
        stop_reason="tool_calls",
    )


class _Lookup(Tool):
    name = "lookup"
    description = "Look a word up."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"word": {"type": "string"}},
        "required": ["word"],
    }

    def __init__(self) -> None:
        self.runs = 0

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.runs += 1
        return ToolResult.success(f"{args['word']}: a word")


def _loop(model: _Scripted, tool: Tool | None = None) -> AgentLoop:
    registry = ToolRegistry(ToolContext())
    registry.register(tool or _Lookup())
    return AgentLoop(model, registry, "You are a test agent.")


async def _turn(loop: AgentLoop, text: str = "go") -> list[Any]:
    return [event async for event in loop.run_turn(text)]


@pytest.mark.asyncio
async def test_a_call_repeated_unchanged_is_not_run_a_third_time():
    lookup = _Lookup()
    same = '{"word": "flow"}'
    model = _Scripted(
        [
            _call("1", "lookup", same),
            # Key order and spacing do not make it a different call.
            _call("2", "lookup", '{ "word":"flow" }'),
            _call("3", "lookup", same),
            _answer("Done."),
        ]
    )

    events = await _turn(_loop(model, lookup))

    results = [e for e in events if e.type == "tool_result"]
    assert lookup.runs == 2
    assert [r.ok for r in results] == [True, True, False]
    assert "already called twice this turn" in results[2].summary
    assert events[-1].type == "turn_end"


@pytest.mark.asyncio
async def test_an_answer_cut_off_by_the_output_limit_is_continued_as_one_message():
    model = _Scripted(
        [
            _answer("The capital of France is", "max_tokens"),
            _answer(" Paris."),
        ]
    )
    loop = _loop(model)

    events = await _turn(loop)

    assistants = [m for m in loop.history if m.role == "assistant"]
    assert [content_text(m.content) for m in assistants] == [
        "The capital of France is Paris."
    ]
    # The request for the rest says why, and that ask is not kept.
    nudge = content_text(model.requests[1].messages[-1].content)
    assert "cut off by the output limit" in nudge
    assert not any("cut off" in content_text(m.content) for m in loop.history)
    assert not [e for e in events if e.type == "error"]


class _Thinking(_Scripted):
    """Thinks, then streams its answer, before each scripted result."""

    async def stream(self, request: CompletionRequest):
        self.requests.append(request)
        result = self.results.pop(0)
        yield StreamReasoningDelta(f"thought {len(self.requests)}")
        yield StreamTextDelta(content_text(result.message.content))
        yield StreamDone(result)


@pytest.mark.asyncio
async def test_a_continued_answer_streams_as_one_message_with_think_on():
    model = _Thinking(
        [
            _answer("The capital of France is", "max_tokens"),
            _answer(" Paris."),
        ]
    )
    loop = _loop(model)

    events = await _turn(loop)

    # The rest streams straight after the first part: thinking between them
    # would split on screen an answer the transcript keeps as one message.
    streamed = [
        (e.type, e.delta) for e in events if e.type in {"reasoning_delta", "text_delta"}
    ]
    assert streamed == [
        ("reasoning_delta", "thought 1"),
        ("text_delta", "The capital of France is"),
        ("text_delta", " Paris."),
    ]
    [answer] = [m for m in loop.history if m.role == "assistant"]
    assert answer.display_reasoning == "thought 1"


@pytest.mark.asyncio
async def test_an_empty_reply_is_asked_for_once_more():
    model = _Scripted([_answer("  "), _answer("Here it is.")])
    loop = _loop(model)

    await _turn(loop)

    assert [content_text(m.content) for m in loop.history if m.role == "assistant"] == [
        "Here it is."
    ]
    assert "was empty" in content_text(model.requests[1].messages[-1].content)


@pytest.mark.asyncio
async def test_two_empty_replies_end_with_a_reason_not_a_blank_bubble():
    model = _Scripted([_answer(None), _answer("")])
    loop = _loop(model)

    events = await _turn(loop)

    errors = [e for e in events if e.type == "error"]
    assert [e.code for e in errors] == ["empty_response"]
    assert not [m for m in loop.history if m.role == "assistant"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "arguments",
    [
        '```json\n{"word": "flow"}\n```',
        '{"word": "flow",}',
        json.dumps(json.dumps({"word": "flow"})),
    ],
    ids=["fenced", "trailing-comma", "double-encoded"],
)
async def test_arguments_a_small_model_wraps_wrongly_still_run(arguments):
    registry = ToolRegistry(ToolContext())
    registry.register(_Lookup())

    result = await registry.dispatch("lookup", arguments)

    assert result.ok, result.error
    assert result.output == "flow: a word"


@pytest.mark.asyncio
async def test_arguments_that_are_not_an_object_are_still_refused():
    registry = ToolRegistry(ToolContext())
    registry.register(_Lookup())

    cut = await registry.dispatch("lookup", '{"word": "fl')
    listed = await registry.dispatch("lookup", '["flow"]')

    assert not cut.ok and "output limit may have cut them off" in (cut.error or "")
    assert not listed.ok and "must be a JSON object" in (listed.error or "")


@pytest.mark.asyncio
async def test_a_misspelled_tool_gets_the_closest_name():
    registry = ToolRegistry(ToolContext())
    registry.register(_Lookup())

    result = await registry.dispatch("lookups", '{"word": "flow"}')

    assert not result.ok and "Did you mean lookup?" in (result.error or "")


def test_a_research_worker_that_crashes_fails_alone(monkeypatch):
    model = RoleModel(
        sub_questions=["Broken sub-question?", "When was Rust 1.0 released?"]
    )
    pipeline, _conversation, _notes = _pipeline(model)
    original = pipeline._run_worker

    async def flaky(item):
        if item.text.startswith("Broken"):
            raise RuntimeError("a bug in one worker")
        await original(item)

    monkeypatch.setattr(pipeline, "_run_worker", flaky)

    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    failed = [
        data
        for data in _research(events, "worker")
        if data.get("status") == "failed" and data.get("error")
    ]
    assert [data["text"] for data in failed] == ["Broken sub-question?"]
    report = pipeline.last_report
    assert report is not None and report.grounded
    assert events[-1].type == "turn_end" and not events[-1].stopped
