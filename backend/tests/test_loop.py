"""
Phase 1 exit criterion, as executable tests:

* the loop drives a real tool round trip (call echo -> observe -> final answer);
* streaming deltas arrive and reconstruct the final answer;
* a turn/token budget stops the loop *gracefully* (summary, not a hard cut);
* the tool/assistant pairing invariant holds in the kept history;
* the registry turns bad tool calls into recoverable observations, never crashes.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.agent.budget import Budget
from app.agent.events import ChatMessage, ToolCall
from app.agent.factory import build_loop
from app.agent.loop import AgentLoop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
    Usage,
)
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry


async def _collect(loop: AgentLoop, prompt: str):
    return [e async for e in loop.run_turn(prompt)]


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_echo_round_trip_reaches_final_answer():
    loop = build_loop()
    events = await _collect(loop, "please echo")

    types = [e.type for e in events]
    assert "tool_call" in types, "the loop must call a tool"
    assert "tool_result" in types, "the loop must feed back an observation"
    assert types[-1] == "turn_end"

    tool_calls = [e for e in events if e.type == "tool_call"]
    assert tool_calls[0].name == "echo"

    tool_results = [e for e in events if e.type == "tool_result"]
    assert tool_results[0].ok
    assert "hello from the loop" in tool_results[0].summary

    # A final assistant answer was produced after the tool round trip.
    final = loop.history[-1]
    assert final.role == "assistant"
    assert "hello from the loop" in (final.content or "")


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_streaming_deltas_reconstruct_the_answer():
    loop = build_loop()
    events = await _collect(loop, "please echo")

    streamed = "".join(e.delta for e in events if e.type == "text_delta")
    assert streamed  # the final answer streamed as deltas
    said = "".join(m.content or "" for m in loop.history if m.role == "assistant")
    assert streamed == said, "part of an answer was streamed and not kept, or kept only"


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_max_turns_stops_gracefully():
    # max_turns=0 means the very first turn check trips the budget.
    loop = build_loop(budget=Budget(max_turns=0))
    events = await _collect(loop, "please echo")

    assert any(
        e.type == "error" and "budget limit reached" in e.message for e in events
    )
    # Its own code (B-206): as run_error it was shown as a provider failure.
    assert [e.code for e in events if e.type == "error"] == ["run_budget_reached"]
    # Graceful: the user still gets a human summary, not just an error code.
    text = "".join(e.delta for e in events if e.type == "text_delta")
    assert "safety limit" in text
    assert events[-1].type == "turn_end"
    # No tool ran, because we stopped before the first model call.
    assert not any(e.type == "tool_call" for e in events)


@pytest.mark.asyncio
async def test_max_tokens_stops_gracefully():
    # A tiny token ceiling with a large seeded history trips the token backstop.
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    huge = ChatMessage(role="user", content="x" * 10_000)
    loop = AgentLoop(
        llm=MockLLMClient(),
        tools=registry,
        system_prompt="sys",
        budget=Budget(max_turns=25, max_tokens=100),
        initial_history=[huge],
    )
    events = await _collect(loop, "hello")
    assert any(e.type == "error" and "max context tokens" in e.message for e in events)
    assert any(e.type == "text_delta" and "safety limit" in e.delta for e in events)


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_tool_messages_are_paired_with_their_assistant():
    """Every tool message must immediately follow the assistant that requested it."""
    loop = build_loop()
    await _collect(loop, "please echo")

    hist = loop.history
    assert any(m.role == "tool" for m in hist), "nothing to pair"
    for i, m in enumerate(hist):
        if m.role != "tool":
            continue
        prev = hist[i - 1]
        assert prev.role == "assistant"
        assert any(tc.id == m.tool_call_id for tc in prev.tool_calls)


@pytest.mark.asyncio
async def test_failing_tool_becomes_an_observation_not_a_crash():
    """A bad tool call (missing required arg) is handed back to the model as an
    error, and the loop keeps going rather than raising."""
    turns = [
        # Call echo with the wrong argument name -> schema validation fails.
        MockTurn(tool_calls=[ToolCall(id="c1", name="echo", arguments='{"wrong": 1}')]),
        # Then recover with a valid answer.
        MockTurn(text="recovered"),
    ]
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    loop = AgentLoop(MockLLMClient(turns), registry, "sys")

    events = await _collect(loop, "go")
    tool_results = [e for e in events if e.type == "tool_result"]
    assert tool_results and not tool_results[0].ok
    assert "schema" in tool_results[0].summary
    assert events[-1].type == "turn_end"
    assert (loop.history[-1].content or "") == "recovered"


@pytest.mark.asyncio
async def test_unknown_tool_is_reported_not_raised():
    turns = [
        MockTurn(tool_calls=[ToolCall(id="c1", name="does_not_exist", arguments="{}")]),
        MockTurn(text="ok"),
    ]
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    loop = AgentLoop(MockLLMClient(turns), registry, "sys")

    events = await _collect(loop, "go")
    tr = next(e for e in events if e.type == "tool_result")
    assert not tr.ok
    assert "unknown tool" in tr.summary


class _NoUsageModel:
    """A provider that reports no usage, or an all-zero one, as some do."""

    def __init__(self, usage: Usage | None) -> None:
        self.usage = usage

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        yield StreamTextDelta(delta="A short answer.")
        yield StreamDone(
            result=CompletionResult(
                message=ChatMessage(role="assistant", content="A short answer."),
                stop_reason="end_turn",
                usage=self.usage,
            )
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("usage", [None, Usage()])
async def test_missing_usage_falls_back_to_an_estimate(usage):
    """B-018: the context meter showed 0 when a provider omitted usage."""

    loop = AgentLoop(_NoUsageModel(usage), ToolRegistry(ToolContext()), "system")
    events = await _collect(loop, "How long is this conversation?")

    [event] = [e for e in events if e.type == "usage"]
    assert event.usage.estimated
    assert event.usage.prompt_tokens > 0 and event.usage.completion_tokens > 0
    assert event.context_tokens == event.usage.total_tokens > 0
