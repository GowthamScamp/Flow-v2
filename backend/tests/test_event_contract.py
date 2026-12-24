"""The window can read every event the server sends.

The two sides describe the same events in two languages. When the server began
to mark failed steps, the window refused the whole message that carried the
mark, and a task with one failed step could not be opened again: each side's
own tests passed. So the real builders write one sample of each shape here, and
``frontend/src/ws/contract.test.ts`` reads that same file with the real decoder.

A changed shape changes the file, which is then written again on purpose:

    FLOW_UPDATE_GOLDEN=1 python -m pytest tests/test_event_contract.py
"""

from __future__ import annotations

import json
import os
import typing
from pathlib import Path
from typing import Any

from app.agent import events as ev
from app.agent.content import ImagePart, TextPart
from app.memory.catalog import AttachmentRow
from app.memory.tree import PathEntry
from app.protocol import canonical_event_payloads
from app.transcript_wire import last_prompt_wire, path_wire

SAMPLES = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "ws" / "contract.json"
)
UPDATE = os.environ.get("FLOW_UPDATE_GOLDEN") == "1"

_ATTACHMENT = AttachmentRow(
    id="att-1",
    session_id="session-1",
    project_id=None,
    filename="photo.png",
    media_type="image/png",
    kind="image",
    byte_size=12,
    sha256="0" * 64,
    created_at=1_700_000_000.0,
)


def _history() -> list[PathEntry]:
    """A conversation that uses every field a restored message can have."""

    messages = [
        ev.ChatMessage(
            role="user",
            content=[
                TextPart(text="Read it"),
                ImagePart(path="attachment:att-1"),
            ],
        ),
        ev.ChatMessage(
            role="assistant",
            content=None,
            tool_calls=[ev.ToolCall("call-1", "read_file", '{"path": "a.txt"}')],
        ),
        ev.ChatMessage(
            role="tool", content="1: a", name="read_file", tool_call_id="call-1"
        ),
        ev.ChatMessage(
            role="tool",
            content="ERROR: no such file",
            name="read_file",
            tool_call_id="call-2",
        ),
        ev.ChatMessage(
            role="assistant",
            content="Half an answ",
            incomplete=True,
            error_code="provider_error",
        ),
    ]
    return [
        PathEntry(
            message=message,
            id=index + 1,
            seq=index,
            branch_index=1 if index == 0 else 0,
            branch_count=2 if index == 0 else 1,
            reasoning="Let me see." if message.role == "assistant" else None,
            sibling_seqs=(0, 9) if index == 0 else (),
            run_id="run-1",
        )
        for index, message in enumerate(messages)
    ]


_USAGE = ev.Usage(10, 5, 15, 2, 0, 0, estimated=True)
_LOOP_EVENTS: list[ev.AgentEvent] = [
    *(ev.StateEvent(state) for state in typing.get_args(ev.AgentState)),
    ev.TextDeltaEvent("Hel"),
    ev.ReasoningDeltaEvent("Hm"),
    ev.ToolCallEvent("read_file", {"path": "a.txt"}, "call-1"),
    ev.ToolResultEvent("read_file", True, "1: a", "call-1", 12),
    ev.ToolResultEvent("read_file", False, "ERROR: no", "call-2", details={"a": 1}),
    ev.UsageEvent(_USAGE, 15, 8_000),
    ev.UsageEvent(ev.Usage(10, 5, 15), 15, 8_000),
    ev.ContextEvent(10, 4_096, 8_000, True),
    ev.ContextSummaryEvent("Earlier: a.", "fallback"),
    ev.PlanEvent([ev.PlanStep("Look"), ev.PlanStep("Fix", "active")]),
    ev.RetryEvent(1, 3, 0.5, "busy"),
    ev.ErrorEvent("It failed.", "provider_error"),
    ev.ResearchEvent("stage", {"stage": "planning"}),
]


def _samples() -> list[dict[str, Any]]:
    pairs = [pair for event in _LOOP_EVENTS for pair in canonical_event_payloads(event)]
    history = _history()
    restored = path_wire(history, {_ATTACHMENT.id: _ATTACHMENT})
    pairs += [
        (
            "ready",
            {
                "mode": "coding",
                "demo": False,
                "session_id": "session-1",
                "history": restored,
                "context_summary": None,
                "usage_totals": None,
                "adapters": {
                    "llm": "ollama",
                    "search": "none",
                    "sandbox": "local",
                    "memory": "none",
                },
            },
        ),
        ("history_replaced", {"history": restored}),
        ("turn_persisted", last_prompt_wire(history) or {}),
    ]
    return [{"type": name, "payload": payload} for name, payload in pairs]


def test_the_samples_the_window_is_tested_with_are_what_the_server_sends() -> None:
    # Compared as JSON: the frontend's formatter lays the file out its own way.
    current = json.loads(json.dumps(_samples()))
    if UPDATE:
        text = json.dumps(current, indent=2, ensure_ascii=False) + "\n"
        SAMPLES.write_text(text, encoding="utf-8", newline="\n")
    assert json.loads(SAMPLES.read_text(encoding="utf-8")) == current, (
        "an event changed its shape; write the samples again with "
        "FLOW_UPDATE_GOLDEN=1, then run the window's contract test"
    )


def test_every_event_of_the_loop_has_a_sample() -> None:
    sampled = {type(event) for event in _LOOP_EVENTS}
    # A turn's end is sent by the connection, as ``run_completed``.
    assert set(typing.get_args(ev.AgentEvent)) - sampled == {ev.TurnEndEvent}
