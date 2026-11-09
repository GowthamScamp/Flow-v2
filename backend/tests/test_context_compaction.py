"""Context compaction (task 2.8).

Near the context limit, older turns are summarized for the request while the
durable history keeps every message. Inside one long turn, older tool outputs
are shortened instead. The summary is written by the compaction model when one
is configured, labelled as a fallback extract otherwise, sent to the UI, and
stored with the conversation so it is still shown after a reload.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, ClassVar, cast

import pytest
from fastapi import WebSocket

from app.agent.budget import Budget, estimate_history_tokens
from app.agent.context import compact_context, compact_tool_outputs
from app.agent.events import (
    AgentEvent,
    ChatMessage,
    ContextSummaryEvent,
    ToolCall,
    TurnEndEvent,
)
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, StreamEvent
from app.llm.mock_client import MockLLMClient, MockTurn
from app.memory.db import SessionStore
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry
from app.ws import _Connection

SUMMARY_HEADER = "Summary of older conversation context."


def _turn(index: int, size: int = 2_000) -> list[ChatMessage]:
    return [
        ChatMessage(role="user", content=f"question {index} " + "q" * size),
        ChatMessage(role="assistant", content=f"answer {index} " + "a" * size),
    ]


def _conversation(turns: int) -> list[ChatMessage]:
    history = [ChatMessage(role="system", content="You are helpful.")]
    for index in range(turns):
        history.extend(_turn(index))
    return history


def _tool_round(index: int, output: str) -> list[ChatMessage]:
    call = ToolCall(id=f"call-{index}", name="dump", arguments="{}")
    return [
        ChatMessage(role="assistant", content=None, tool_calls=[call]),
        ChatMessage(role="tool", content=output, tool_call_id=call.id, name="dump"),
    ]


def test_a_conversation_within_its_limit_is_sent_unchanged() -> None:
    history = _conversation(2)
    compacted, summary = compact_context(history, 100_000)
    assert compacted == history and summary is None


def test_older_turns_are_summarized_and_recent_turns_kept_whole() -> None:
    history = _conversation(12)
    limit = 4_096

    compacted, summary = compact_context(history, limit)

    assert summary is not None and "question 0" in summary
    assert compacted[0] == history[0]  # the mode's instructions come first
    assert str(compacted[1].content).startswith(SUMMARY_HEADER)
    recent = compacted[2:]
    assert recent == history[-len(recent) :]  # a suffix of whole turns
    assert recent[0].role == "user"
    assert estimate_history_tokens(compacted) <= limit
    assert len(history) == 25  # the durable history is never touched


def test_a_tool_round_is_never_split() -> None:
    history = [ChatMessage(role="system", content="sys")]
    for index in range(8):
        history.append(ChatMessage(role="user", content=f"task {index} " + "u" * 1_500))
        history.extend(_tool_round(index, "o" * 1_500))
        history.append(ChatMessage(role="assistant", content="done " + "d" * 1_500))

    compacted, summary = compact_context(history, 4_096)

    assert summary is not None
    kept = [m for m in compacted if m.role != "system"]
    assert kept[0].role == "user"
    for position, message in enumerate(kept):
        if message.role == "tool":
            previous = kept[position - 1]
            assert previous.role == "assistant"
            assert message.tool_call_id in {call.id for call in previous.tool_calls}


def test_the_summary_shrinks_until_the_request_fits() -> None:
    history = [ChatMessage(role="system", content="sys")]
    for index in range(30):
        history.extend(_turn(index, size=600))
    compacted, summary = compact_context(history, 2_048)
    assert summary is not None
    assert estimate_history_tokens(compacted) <= 2_048


def test_older_tool_outputs_are_shortened_and_the_latest_kept() -> None:
    history = [ChatMessage(role="user", content="fix it")]
    for index in range(3):
        history.extend(_tool_round(index, f"output {index} " + "x" * 5_000))

    compacted, digest = compact_tool_outputs(history)

    assert digest is not None and "tool:dump" in digest
    outputs = [str(m.content) for m in compacted if m.role == "tool"]
    assert all(
        text.startswith("Earlier tool output summarized") for text in outputs[:2]
    )
    assert all(len(text) < 1_000 for text in outputs[:2])
    assert outputs[2] == history[-1].content
    assert [m.tool_call_id for m in compacted] == [m.tool_call_id for m in history]


class _Recording(MockLLMClient):
    """Remembers every request it was sent."""

    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


class _Dump(Tool):
    name = "dump"
    description = "Returns a long output."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"part": {"type": "integer"}},
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success("y" * 8_000)


def _loop(
    llm: MockLLMClient, *, max_tokens: int, history: list[ChatMessage]
) -> AgentLoop:
    registry = ToolRegistry(ToolContext())
    registry.register(_Dump())
    return AgentLoop(
        llm,
        registry,
        "You are helpful.",
        budget=Budget(max_tokens=max_tokens),
        initial_history=history,
    )


async def _events(loop: AgentLoop, prompt: str) -> list[AgentEvent]:
    return [event async for event in loop.run_turn(prompt)]


@pytest.mark.asyncio
async def test_a_long_conversation_is_summarized_by_the_compaction_model() -> None:
    main = _Recording([MockTurn(text="final answer")])
    summarizer = _Recording([MockTurn(text="SUMMARY: the user asked twelve things.")])
    loop = _loop(main, max_tokens=4_096, history=_conversation(12)[1:])
    loop.configure_context("unknown", compaction_llm=summarizer)

    events = await _events(loop, "and one more")

    [summary] = [e for e in events if isinstance(e, ContextSummaryEvent)]
    assert summary.source == "model"
    assert summary.summary.startswith("SUMMARY:")
    assert loop.context_summary == summary.summary
    assert len(summarizer.requests) == 1  # the cheap model wrote it
    [request] = main.requests
    system_text = " ".join(
        str(m.content) for m in request.messages if m.role == "system"
    )
    assert "SUMMARY: the user asked twelve things." in system_text
    assert all("question 0 " not in str(m.content) for m in request.messages)
    assert request.messages[-1].content == "and one more"
    assert isinstance(events[-1], TurnEndEvent) and not events[-1].stopped
    assert len(loop.history) == 1 + 24 + 2  # nothing durable was dropped


@pytest.mark.asyncio
async def test_without_a_compaction_model_the_summary_is_a_labelled_extract() -> None:
    main = _Recording([MockTurn(text="final answer")])
    loop = _loop(main, max_tokens=4_096, history=_conversation(12)[1:])

    events = await _events(loop, "and one more")

    [summary] = [e for e in events if isinstance(e, ContextSummaryEvent)]
    assert summary.source == "fallback"
    assert summary.summary.startswith("Fallback summary")


@pytest.mark.asyncio
async def test_one_long_turn_shortens_its_older_tool_outputs() -> None:
    # Different parts: the same call repeated would be refused the third
    # time (B-123) and never grow the turn.
    main = _Recording(
        [
            MockTurn(
                tool_calls=[
                    ToolCall(
                        id=f"call-{part}", name="dump", arguments=f'{{"part": {part}}}'
                    )
                ]
            )
            for part in range(7)
        ]
        + [MockTurn(text="done")]
    )
    loop = _loop(main, max_tokens=11_000, history=[])

    events = await _events(loop, "investigate")

    assert any(isinstance(e, ContextSummaryEvent) for e in events)
    last = main.requests[-1]
    outputs = [str(m.content) for m in last.messages if m.role == "tool"]
    assert outputs[0].startswith("Earlier tool output summarized")
    assert outputs[-1] == "y" * 8_000
    durable = [m for m in loop.history if m.role == "tool"]
    assert all(m.content == "y" * 8_000 for m in durable)
    assert isinstance(events[-1], TurnEndEvent) and not events[-1].stopped


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send_json(self, value: dict[str, Any]) -> None:
        self.events.append(value)


class _SummarizingLoop:
    history: ClassVar[list[ChatMessage]] = []
    context_summary = "Earlier: the user set up the project."
    #: The coding run shares one step budget (batch 6).
    max_turns = 25
    steps_taken = 1

    def set_recollections(self, _items: list[str]) -> None:
        return None

    async def run_turn(
        self, _text: str, *, cancel: object = None, max_turns: int | None = None
    ) -> AsyncIterator[AgentEvent]:
        yield ContextSummaryEvent(summary=self.context_summary, source="model")
        yield TurnEndEvent(stopped=False)

    def seal_failed_turn(self) -> None:
        return None

    def take_steering(self) -> list[str]:
        return []

    def background_commands(self) -> list[str]:
        return []

    async def stop_background_commands(self) -> None:
        return None


@pytest.mark.asyncio
async def test_the_summary_is_stored_with_the_conversation(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "summary.db")
    session_id = await store.create_session("chat")
    socket = _Socket()
    connection = _Connection(
        cast(WebSocket, socket),
        cast(AgentLoop, _SummarizingLoop()),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )

    await connection.run_prompt("hello")

    row = await store.get_session(session_id)
    assert row is not None
    assert row.context_summary == "Earlier: the user set up the project."
    sent = [e for e in socket.events if e["type"] == "context_summary"]
    assert sent and sent[0]["payload"]["summary"] == row.context_summary
