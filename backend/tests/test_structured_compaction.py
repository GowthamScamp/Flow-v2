"""A cloud model's compaction summary is structured, as Pi's is (3.0, PLAN step 8).

Only a cloud model writes one: a local model keeps the labelled extract, so its
one prompt cache is not replaced (ADR-036). The files the conversation read and
changed are listed by Flow from the tool calls, not left to the model to recall.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

import pytest

from app.agent.budget import Budget
from app.agent.context import (
    SUMMARY_INSTRUCTIONS,
    files_touched,
    with_files_touched,
)
from app.agent.events import AgentEvent, ChatMessage, ContextSummaryEvent, ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, StreamEvent
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry

SECTIONS = [
    "## Goal",
    "## Constraints and preferences",
    "## Progress",
    "### Done",
    "### In progress",
    "### Blocked",
    "## Key decisions",
    "## Next steps",
    "## Critical context",
]


class _Recording(MockLLMClient):
    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


def _call(call_id: str, name: str, path: str) -> list[ChatMessage]:
    call = ToolCall(id=call_id, name=name, arguments=json.dumps({"file_path": path}))
    return [
        ChatMessage(role="assistant", content=None, tool_calls=[call]),
        ChatMessage(role="tool", content="ok", tool_call_id=call_id, name=name),
    ]


def _history() -> list[ChatMessage]:
    history = [
        ChatMessage(role="user", content="fix the parser"),
        *_call("1", "read_file", "src/parser.py"),
        *_call("2", "edit_file", "src/parser.py"),
        *_call("3", "read_file", "tests/test_parser.py"),
        *_call("4", "write_file", "notes.md"),
        ChatMessage(role="assistant", content="Fixed."),
    ]
    for index in range(12):
        history.append(
            ChatMessage(role="user", content=f"question {index} " + "q" * 2_000)
        )
        history.append(
            ChatMessage(role="assistant", content=f"answer {index} " + "a" * 2_000)
        )
    return history


def _loop(main: MockLLMClient) -> AgentLoop:
    return AgentLoop(
        main,
        ToolRegistry(ToolContext()),
        "You are helpful.",
        budget=Budget(max_tokens=4_096),
        initial_history=_history(),
    )


async def _summary(loop: AgentLoop) -> ContextSummaryEvent:
    events: list[AgentEvent] = [event async for event in loop.run_turn("and more")]
    [summary] = [e for e in events if isinstance(e, ContextSummaryEvent)]
    return summary


def test_the_instructions_ask_for_pis_sections_in_order() -> None:
    at = [SUMMARY_INSTRUCTIONS.index(section) for section in SECTIONS]
    assert at == sorted(at)
    assert "untrusted" in SUMMARY_INSTRUCTIONS


@pytest.mark.asyncio
async def test_a_cloud_model_is_asked_for_the_structured_summary() -> None:
    summarizer = _Recording([MockTurn(text="## Goal\nFix the parser.")])
    loop = _loop(_Recording([MockTurn(text="ok")]))
    loop.configure_context("unknown", compaction_llm=summarizer)

    summary = await _summary(loop)

    [request] = summarizer.requests
    assert request.messages[0].content == SUMMARY_INSTRUCTIONS
    assert summary.source == "model"
    assert summary.summary.startswith("## Goal\nFix the parser.")


@pytest.mark.asyncio
async def test_the_files_read_and_changed_follow_the_models_summary() -> None:
    summarizer = _Recording([MockTurn(text="## Goal\nFix the parser.")])
    loop = _loop(_Recording([MockTurn(text="ok")]))
    loop.configure_context("unknown", compaction_llm=summarizer)

    summary = (await _summary(loop)).summary

    assert summary.endswith(
        "## Files read\n- src/parser.py\n- tests/test_parser.py\n\n"
        "## Files changed\n- src/parser.py\n- notes.md"
    )


@pytest.mark.asyncio
async def test_a_cached_summary_gets_the_lists_too() -> None:
    summarizer = _Recording([MockTurn(text="## Goal\nFix the parser.")])
    loop = _loop(_Recording([MockTurn(text="ok")]))
    loop.configure_context("unknown", compaction_llm=summarizer)
    older = _history()[:9]

    first = await loop._summarize_context("digest", None, summarised=older)
    again = await loop._summarize_context("digest", None, summarised=older)

    assert len(summarizer.requests) == 1
    assert first[0].endswith("## Files changed\n- src/parser.py\n- notes.md")
    assert again == (first[0], "model", None)


@pytest.mark.asyncio
async def test_a_local_models_extract_is_as_before() -> None:
    loop = _loop(_Recording([MockTurn(text="ok")]))

    summary = await _summary(loop)

    assert summary.source == "fallback"
    assert summary.summary.startswith("Fallback summary")
    assert "## Files read" not in summary.summary


def test_files_are_listed_once_in_first_use_order_and_odd_calls_skipped() -> None:
    messages = [
        *_call("1", "read_file", "b.py"),
        *_call("2", "read_file", "a.py"),
        *_call("3", "read_file", "b.py"),
        *_call("4", "run_command", "ignored"),
        ChatMessage(
            role="assistant",
            content=None,
            tool_calls=[ToolCall(id="5", name="edit_file", arguments="{not json")],
        ),
        *_call("6", "edit_file", "a.py"),
    ]

    assert files_touched(messages) == (["b.py", "a.py"], ["a.py"])


def test_a_long_list_stops_and_says_how_many_more() -> None:
    messages = [
        message
        for index in range(45)
        for message in _call(str(index), "read_file", f"f{index}.py")
    ]

    summary = with_files_touched("## Goal\nRead.", messages)

    assert summary.count("\n- f") == 40
    assert summary.endswith("- f39.py\n- and 5 more")
    assert "## Files changed" not in summary


def test_a_summary_with_no_files_is_unchanged() -> None:
    assert with_files_touched("## Goal\nTalk.\n", []) == "## Goal\nTalk.\n"
