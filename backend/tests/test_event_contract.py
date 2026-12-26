"""The window can read every event the server sends.

The two sides describe the same events in two languages. When the server began
to mark failed steps, the window refused the whole message that carried the
mark, and a task with one failed step could not be opened again: each side's
own tests passed. So the real builders write one sample of each shape here, and
``frontend/src/ws/contract.test.ts`` reads that same file with the real decoder.

The frames ``ws.py`` builds itself come from a scripted run through the real socket
(contract_run.py), and every name it can send has a sample or a reason below.

A changed shape changes the file, which is then written again on purpose:

    FLOW_UPDATE_GOLDEN=1 python -m pytest tests/test_event_contract.py
"""

from __future__ import annotations

import ast
import asyncio
import json
import os
import typing
from pathlib import Path
from typing import Any

import pytest

from app import ws as ws_module
from app.agent import events as ev
from app.agent.content import ImagePart, TextPart
from app.memory.catalog import AttachmentRow
from app.memory.tree import PathEntry
from app.protocol import canonical_event_payloads
from app.transcript_wire import last_prompt_wire, path_wire
from tests.contract_run import record, record_code_graph, samples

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
    ev.SteeringReadEvent(2),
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


#: Sent by ``ws.py`` and left without a sample, with the reason.
_WITHOUT_A_SAMPLE = {
    "prompt_ack": "only the socket's own bookkeeping reads it (ws/client.ts)",
    "message_completed": "repeats the deltas, so the window ignores it",
}
#: Names ``ws.py`` passes on without spelling them out, by how it writes them.
_PASSED_ON = {
    # The loop's events: _LOOP_EVENTS has one of each.
    "event_type",
    # The code graph's: record_code_graph.
    "str(event.get('type', 'graph_status'))",
}


def _sent_by_ws() -> tuple[set[str], set[str]]:
    """The event names in ``ws.py``, and the ones it does not spell out."""

    tree = ast.parse(Path(ws_module.__file__).read_text(encoding="utf-8"))
    named: set[str] = set()
    passed_on: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("send", "envelope")
            and node.args
        ):
            name = node.args[0]
            if isinstance(name, ast.Constant) and isinstance(name.value, str):
                named.add(name.value)
            else:
                passed_on.add(ast.unparse(name))
    return named, passed_on


@pytest.fixture(scope="module")
def current(tmp_path_factory: pytest.TempPathFactory) -> list[dict[str, Any]]:
    """Every sample, as this version of the server makes it."""

    root = tmp_path_factory.mktemp("contract")
    with pytest.MonkeyPatch.context() as patch:
        frames = record(root, patch)
    named, _passed_on = _sent_by_ws()
    graph = asyncio.run(record_code_graph(root))
    direct = samples(frames, named - set(_WITHOUT_A_SAMPLE), root)
    everything = _samples() + direct + samples(graph, {g["type"] for g in graph}, root)
    # Compared as JSON: the frontend's formatter lays the file out its own way.
    result: list[dict[str, Any]] = json.loads(json.dumps(everything))
    return result


def test_how_fast_the_answer_was_stored_does_not_change_a_sample(tmp_path) -> None:
    # Text is sent in pieces cut by a 16 ms timer, so a faster disk gives others.
    def spoken(kind: str, *pieces: str) -> list[dict[str, Any]]:
        return [{"type": kind, "payload": {"delta": piece}} for piece in pieces]

    for kind in ("message_delta", "thinking_delta"):
        slow = samples(spoken(kind, "# ", "Who", " painted it?"), {kind}, tmp_path)
        fast = samples(spoken(kind, "# Who painted it? " * 20), {kind}, tmp_path)
        assert len(slow) == 1
        assert slow == fast


def test_every_event_the_connection_sends_has_a_sample(current) -> None:
    named, passed_on = _sent_by_ws()
    sampled = {sample["type"] for sample in current}

    assert named - sampled - set(_WITHOUT_A_SAMPLE) == set(), (
        "ws.py sends an event the window is not tested with: have contract_run.py "
        "bring it about, or say in _WITHOUT_A_SAMPLE why it has no sample"
    )
    assert set(_WITHOUT_A_SAMPLE) <= named, "a reason for an event no longer sent"
    assert passed_on == _PASSED_ON
    assert {"graph_progress", "graph_status", "graph_updated"} <= sampled


def test_the_samples_the_window_is_tested_with_are_what_the_server_sends(
    current,
) -> None:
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
