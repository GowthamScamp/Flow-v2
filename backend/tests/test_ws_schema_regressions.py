from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest
from pydantic import ValidationError

from app.agent.events import ChatMessage, ToolCall
from app.agent.factory import build_loop
from app.memory.db import RunRow, SessionStore
from app.ws import (
    _CLIENT_MESSAGE_ADAPTER,
    _Connection,
    _forward_terminal_summary,
    _relay_active_run,
    _replay_persisted_run,
)


def test_approval_requires_a_real_json_boolean():
    parsed = _CLIENT_MESSAGE_ADAPTER.validate_python(
        {"type": "approval", "id": "approval-1", "approved": False}, strict=True
    )
    assert parsed.approved is False
    with pytest.raises(ValidationError):
        _CLIENT_MESSAGE_ADAPTER.validate_python(
            {"type": "approval", "id": "approval-1", "approved": "false"}, strict=True
        )


@pytest.mark.parametrize(
    "message",
    [
        {"type": "prompt", "text": "hello", "unexpected": True},
        {"type": "terminal_input"},
        {"type": "unknown"},
        ["prompt", "hello"],
    ],
)
def test_client_messages_are_strict_and_discriminated(message):
    with pytest.raises(ValidationError):
        _CLIENT_MESSAGE_ADAPTER.validate_python(message, strict=True)


@pytest.mark.usefixtures("scripted_headless")
def test_failed_turn_sealing_completes_dangling_tool_calls_once():
    loop = build_loop()
    loop.history.extend(
        [
            ChatMessage(role="user", content="read both"),
            ChatMessage(
                role="assistant",
                tool_calls=[
                    ToolCall(id="call-1", name="echo", arguments="{}"),
                    ToolCall(id="call-2", name="echo", arguments="{}"),
                ],
            ),
            ChatMessage(
                role="tool", content="done", tool_call_id="call-1", name="echo"
            ),
        ]
    )

    loop.seal_failed_turn()
    loop.seal_failed_turn()

    results = [message for message in loop.history if message.role == "tool"]
    assert [message.tool_call_id for message in results] == ["call-1", "call-2"]
    assert (
        sum(
            message.role == "assistant"
            and message.content == "Turn ended because an internal run error occurred."
            for message in loop.history
        )
        == 1
    )


class _ReplayStore:
    def __init__(
        self,
        count: int,
        *,
        completed: RunRow | None = None,
        terminal_recorded: bool = False,
    ) -> None:
        self.events = [
            SimpleNamespace(sequence=sequence, payload={"sequence": sequence})
            for sequence in range(1, count + 1)
        ]
        self.calls: list[int] = []
        self.completed = completed
        self.terminal_recorded = terminal_recorded

    async def run_events(
        self, _run_id: str, *, after_sequence: int, limit: int
    ) -> list[SimpleNamespace]:
        self.calls.append(after_sequence)
        return [event for event in self.events if event.sequence > after_sequence][
            :limit
        ]

    async def get_run(self, _run_id: str):
        return self.completed

    async def has_run_event(self, _run_id: str, event_type: str) -> bool:
        return event_type == "run_completed" and self.terminal_recorded


class _ReplayConnection:
    detached = False

    def __init__(self) -> None:
        self.frames: list[dict[str, int]] = []

    async def forward_persisted(self, frame: dict[str, int]) -> bool:
        self.frames.append(frame)
        return True


async def test_completed_run_replay_drains_more_than_one_page_in_order():
    store = _ReplayStore(1_005)
    connection = _ReplayConnection()

    cursor = await _replay_persisted_run(
        connection,
        cast(SessionStore, store),
        "completed-run",
        after_sequence=0,
        drain_all=True,
    )

    assert cursor == 1_005
    assert [frame["sequence"] for frame in connection.frames] == list(range(1, 1_006))
    assert store.calls == [0, 1_000]


async def test_active_run_replay_yields_to_live_relay_after_one_page():
    store = _ReplayStore(1_005)
    connection = _ReplayConnection()

    cursor = await _replay_persisted_run(
        connection,
        cast(SessionStore, store),
        "active-run",
        after_sequence=0,
        drain_all=False,
    )

    assert cursor == 1_000
    assert len(connection.frames) == 1_000
    assert store.calls == [0]


async def test_live_relay_drains_every_final_page_after_run_completion(monkeypatch):
    import app.ws as ws_module

    store = _ReplayStore(2_005)
    connection = _ReplayConnection()
    monkeypatch.setattr(ws_module, "active_session_task", lambda _session_id: None)

    await _relay_active_run(
        connection,
        cast(SessionStore, store),
        "session-1",
        "active-run",
        0,
    )

    assert [frame["sequence"] for frame in connection.frames] == list(range(1, 2_006))
    assert store.calls == [0, 1_000, 2_000]


def _completed_run(*, retain_history: bool = True) -> RunRow:
    return RunRow(
        id="active-run",
        session_id="session-1",
        turn_id="turn-1",
        status="completed",
        started_at=1.0,
        completed_at=2.0,
        outcome="success",
        retain_history=retain_history,
    )


async def test_live_relay_does_not_duplicate_a_persisted_terminal(monkeypatch):
    import app.ws as ws_module

    store = _ReplayStore(
        1,
        completed=_completed_run(),
        terminal_recorded=True,
    )
    connection = _ReplayConnection()
    monkeypatch.setattr(ws_module, "active_session_task", lambda _session_id: None)

    await _relay_active_run(
        connection,
        cast(SessionStore, store),
        "session-1",
        "active-run",
        0,
    )

    assert connection.frames == [{"sequence": 1}]


async def test_live_relay_synthesizes_a_missing_terminal(monkeypatch):
    import app.ws as ws_module

    store = _ReplayStore(0, completed=_completed_run(), terminal_recorded=False)
    connection = _ReplayConnection()
    monkeypatch.setattr(ws_module, "active_session_task", lambda _session_id: None)

    await _relay_active_run(
        connection,
        cast(SessionStore, store),
        "session-1",
        "active-run",
        8,
    )

    assert len(connection.frames) == 1
    assert connection.frames[0]["type"] == "run_completed"
    assert connection.frames[0]["sequence"] == 9


async def test_live_relay_stops_when_a_later_run_owns_the_session(monkeypatch):
    import app.ws as ws_module

    store = _ReplayStore(1, completed=_completed_run(), terminal_recorded=True)
    connection = _ReplayConnection()
    monkeypatch.setattr(
        ws_module,
        "active_session_run_id",
        lambda _session_id: "later-run",
    )

    await _relay_active_run(
        connection,
        cast(SessionStore, store),
        "session-1",
        "active-run",
        0,
    )

    assert connection.frames == [{"sequence": 1}]
    assert store.calls == [0, 1]


async def test_private_reconnect_gets_only_a_sanitized_terminal_summary():
    connection = _ReplayConnection()
    run = RunRow(
        id="private-run",
        session_id="session-1",
        turn_id="turn-1",
        status="cancelled",
        started_at=1.0,
        completed_at=2.0,
        outcome="cancelled",
        error_code="stopped",
        usage={"total_tokens": 3},
        snapshot=None,
        retain_history=False,
    )

    assert await _forward_terminal_summary(
        cast(_Connection, connection),
        run,
        after_sequence=41,
    )

    assert len(connection.frames) == 1
    frame = connection.frames[0]
    assert frame["type"] == "run_completed"
    assert frame["sequence"] == 42
    assert frame["run_id"] == "private-run"
    assert frame["payload"] == {
        "status": "cancelled",
        "outcome": "cancelled",
        "stopped": True,
        "error_code": "stopped",
        "error": None,
    }
    assert "usage" not in frame["payload"]
