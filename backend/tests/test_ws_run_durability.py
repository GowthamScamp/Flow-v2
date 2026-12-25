from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import WebSocket

from app.agent.events import ChatMessage, TurnEndEvent
from app.agent.factory import build_loop
from app.agent.loop import AgentLoop
from app.memory.db import SessionStore
from app.memory.vector import VectorStore
from app.settings.service import SettingsService
from app.ws import _Connection


class _RecordingSocket:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def send_json(self, value: dict) -> None:
        self.events.append(value)


class _CompletingLoop:
    def take_steering(self) -> list[str]:
        return []

    def background_commands(self) -> list[str]:
        return []

    async def stop_background_commands(self) -> None:
        return None

    def __init__(self) -> None:
        self.history: list = []
        self.context_summary = None
        self.run_calls = 0

    def set_recollections(self, _items) -> None:
        pass

    #: The coding run shares one step budget (batch 6).
    max_turns = 25
    steps_taken = 1

    async def run_turn(self, _text: str, *, cancel=None, max_turns=None):
        self.run_calls += 1
        yield TurnEndEvent(stopped=False)

    def seal_failed_turn(self) -> None:
        pass


class _FailingRecallVectors:
    @property
    def name(self) -> str:
        return "qdrant-degraded"

    async def recall(self, *_args, **_kwargs):
        raise OSError("vector service unavailable")

    async def remember(self, *_args, **_kwargs) -> None:
        raise AssertionError("an empty test turn must not be indexed")


class _BlockingHistoryLoop(_CompletingLoop):
    def __init__(self, history: list[ChatMessage]) -> None:
        super().__init__()
        self.history = list(history)
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    #: The coding run shares one step budget (batch 6).
    max_turns = 25
    steps_taken = 1

    async def run_turn(self, text: str, *, cancel=None, max_turns=None):
        self.run_calls += 1
        self.history.append(ChatMessage(role="user", content=text))
        self.started.set()
        await self.release.wait()
        self.history.append(ChatMessage(role="assistant", content="detached answer"))
        yield TurnEndEvent(stopped=False)


@pytest.mark.asyncio
async def test_prompt_is_persisted_before_a_degraded_recall_error(tmp_path) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    # Only a task whose older messages were shortened looks them up again.
    loop.context_summary = "Summary of older messages."
    store = SessionStore(tmp_path / "degraded-recall.db")
    session_id = await store.create_session("skeleton")
    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        vectors=cast(VectorStore, _FailingRecallVectors()),
        audit_enabled=False,
    )

    await connection.run_prompt("restore this prompt first")

    run = (await store.runs(session_id, 1))[0]
    events = await store.run_events(run.id, after_sequence=-1)
    assert events[0].event_type == "prompt_started"
    assert events[0].payload["payload"] == {"text": "restore this prompt first"}
    assert events[1].event_type == "error"
    assert events[1].payload["payload"]["code"] == "memory_degraded"
    assert [event.event_type for event in events].count("prompt_started") == 1


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_reconnected_loop_rehydrates_retained_run_before_follow_up(
    tmp_path,
) -> None:
    store = SessionStore(tmp_path / "retained-reconnect.db")
    session_id = await store.create_session("skeleton", title="existing")
    prior = [
        ChatMessage(role="user", content="earlier prompt"),
        ChatMessage(role="assistant", content="earlier answer"),
    ]
    await store.append_many(session_id, prior)

    owner_socket = _RecordingSocket()
    owner_loop = _BlockingHistoryLoop(prior)
    owner = _Connection(
        owner_socket,
        cast(AgentLoop, owner_loop),
        store=store,
        session_id=session_id,
        persisted=len(owner_loop.history),
        audit_enabled=False,
    )
    owner_task = asyncio.create_task(owner.run_prompt("detached prompt"))
    await owner_loop.started.wait()
    run_id = next(
        event["run_id"]
        for event in owner_socket.events
        if event["type"] == "prompt_started"
    )

    # This is the replacement socket's model loop: it was built while the
    # original owner was still running, so it only has the old durable prefix.
    replacement_loop = build_loop(initial_history=await store.messages(session_id))
    replacement = _Connection(
        cast(WebSocket, _RecordingSocket()),
        replacement_loop,
        store=store,
        session_id=session_id,
        persisted=len(replacement_loop.history),
        audit_enabled=False,
    )
    replacement.refresh_history_after(run_id)

    owner_loop.release.set()
    await owner_task

    assert await replacement.refresh_history_if_needed() is True
    assert [
        (message.role, message.content)
        for message in replacement_loop.history
        if message.role != "system"
    ] == [
        ("user", "earlier prompt"),
        ("assistant", "earlier answer"),
        ("user", "detached prompt"),
        ("assistant", "detached answer"),
    ]

    # The refreshed watermark must keep a follow-up save from duplicating any
    # history that the detached owner already committed.
    replacement_loop.history.append(ChatMessage(role="user", content="follow up"))
    await replacement._persist_tail()
    stored = await store.messages(session_id)
    assert [message.content for message in stored] == [
        "earlier prompt",
        "earlier answer",
        "detached prompt",
        "detached answer",
        "follow up",
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_reconnected_loop_does_not_import_private_run_history(tmp_path) -> None:
    store = SessionStore(tmp_path / "private-reconnect.db")
    session_id = await store.create_session("skeleton", title="existing")
    prior = [ChatMessage(role="user", content="durable prefix")]
    await store.append_many(session_id, prior)

    owner_loop = _BlockingHistoryLoop(prior)
    owner = _Connection(
        cast(WebSocket, _RecordingSocket()),
        cast(AgentLoop, owner_loop),
        store=store,
        session_id=session_id,
        persisted=len(owner_loop.history),
        retain_history=False,
        audit_enabled=False,
    )
    owner_task = asyncio.create_task(owner.run_prompt("private prompt"))
    await owner_loop.started.wait()
    private_run = (await store.runs(session_id, 1))[0]

    replacement_loop = build_loop(initial_history=await store.messages(session_id))
    replacement = _Connection(
        cast(WebSocket, _RecordingSocket()),
        replacement_loop,
        store=store,
        session_id=session_id,
        persisted=len(replacement_loop.history),
        audit_enabled=False,
    )
    replacement.refresh_history_after(private_run.id)
    owner_loop.release.set()
    await owner_task

    assert await replacement.refresh_history_if_needed() is False
    assert [
        message.content
        for message in replacement_loop.history
        if message.role != "system"
    ] == ["durable prefix"]
    assert [message.content for message in await store.messages(session_id)] == [
        "durable prefix"
    ]


@pytest.mark.asyncio
async def test_run_is_durable_before_prompt_is_acknowledged(tmp_path) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()

    class _FailingCreateStore:
        async def create_run(self, *_args, **_kwargs):
            raise OSError("disk unavailable")

    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=cast(SessionStore, _FailingCreateStore()),
        session_id="session-1",
        audit_enabled=False,
    )

    await connection.run_prompt("must not execute")

    assert loop.run_calls == 0
    assert "prompt_ack" not in [event["type"] for event in socket.events]
    assert socket.events[-2]["payload"]["code"] == "run_persistence_unavailable"
    assert socket.events[-1]["type"] == "run_completed"
    assert socket.events[-1]["payload"]["status"] == "failed"


@pytest.mark.asyncio
async def test_finalization_failure_is_not_reported_as_success(
    tmp_path, monkeypatch
) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    store = SessionStore(tmp_path / "finish-failure.db")
    session_id = await store.create_session("skeleton")

    async def fail_finish(*_args, **_kwargs):
        raise OSError("database became read-only")

    monkeypatch.setattr(store, "finish_run", fail_finish)
    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )

    await connection.run_prompt("finish honestly")

    terminal = [event for event in socket.events if event["type"] == "run_completed"]
    assert len(terminal) == 1
    assert terminal[0]["payload"]["status"] == "failed"
    assert terminal[0]["payload"]["error_code"] == "run_finalization_failed"
    assert not any(
        event["type"] == "notification"
        and event["payload"]["title"].endswith("completed")
        for event in socket.events
    )
    stored = await store.get_run(terminal[0]["run_id"])
    assert stored is not None
    assert stored.completed_at is None


@pytest.mark.asyncio
async def test_private_finalization_failure_still_scrubs_content(
    tmp_path, monkeypatch
) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    store = SessionStore(tmp_path / "private-finish-failure.db")
    session_id = await store.create_session("skeleton")

    async def fail_finish(*_args, **_kwargs):
        raise OSError("database became read-only")

    monkeypatch.setattr(store, "finish_run", fail_finish)
    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        retain_history=False,
        audit_enabled=False,
    )

    await connection.run_prompt("do not retain me")

    terminal = [event for event in socket.events if event["type"] == "run_completed"][
        -1
    ]
    run_id = terminal["run_id"]
    stored = await store.get_run(run_id)
    assert stored is not None
    assert stored.completed_at is None
    assert stored.snapshot is None
    assert await store.run_events(run_id, after_sequence=-1) == []


@pytest.mark.asyncio
async def test_private_cleanup_failure_is_reported_as_fatal(
    tmp_path, monkeypatch
) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    store = SessionStore(tmp_path / "private-cleanup-failure.db")
    session_id = await store.create_session("skeleton")

    async def fail_operation(*_args, **_kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(store, "finish_run", fail_operation)
    monkeypatch.setattr(store, "scrub_run_content", fail_operation)
    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        retain_history=False,
        audit_enabled=False,
    )

    await connection.run_prompt("sensitive content")

    terminal = [event for event in socket.events if event["type"] == "run_completed"][
        -1
    ]
    assert terminal["payload"]["status"] == "failed"
    assert terminal["payload"]["error_code"] == "privacy_cleanup_failed"
    privacy_errors = [
        event
        for event in socket.events
        if event["type"] == "error"
        and event["payload"].get("code") == "privacy_cleanup_failed"
    ]
    assert len(privacy_errors) == 1
    assert privacy_errors[0]["payload"]["fatal"] is True


@pytest.mark.asyncio
async def test_each_run_snapshots_current_privacy_settings(tmp_path) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    store = SessionStore(tmp_path / "per-run-privacy.db")
    session_id = await store.create_session("skeleton")

    class _ChangingSettings:
        def __init__(self) -> None:
            self.values = iter([(True, False), (False, False)])

        def get_settings(self):
            retain, audit = next(self.values)
            return SimpleNamespace(
                privacy=SimpleNamespace(
                    retain_history=retain,
                    audit_enabled=audit,
                )
            )

    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        settings_service=cast(SettingsService, _ChangingSettings()),
    )

    await connection.run_prompt("retained turn")
    await connection.run_prompt("private turn")

    runs = await store.runs(session_id, 10)
    assert [run.retain_history for run in runs] == [False, True]
    assert all(run.completed_at is not None for run in runs)


@pytest.mark.asyncio
async def test_unreadable_privacy_settings_fail_closed(tmp_path) -> None:
    socket = _RecordingSocket()
    loop = _CompletingLoop()
    store = SessionStore(tmp_path / "privacy-read-failure.db")
    session_id = await store.create_session("skeleton")

    class _BrokenSettings:
        def get_settings(self):
            raise OSError("settings database unavailable")

    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        retain_history=True,
        audit_enabled=True,
        settings_service=cast(SettingsService, _BrokenSettings()),
    )

    await connection.run_prompt("private by default")

    run = (await store.runs(session_id, 1))[0]
    assert run.retain_history is False
    assert run.snapshot is None
    warning = [
        event
        for event in socket.events
        if event["type"] == "error"
        and event["payload"].get("code") == "privacy_settings_unavailable"
    ]
    assert len(warning) == 1


@pytest.mark.asyncio
async def test_code_graph_events_stay_out_of_the_run_log(tmp_path) -> None:
    """They describe the workspace, not a run: replayed after a reconnect they
    would wind the graph back to an old state (B-117)."""

    socket = _RecordingSocket()
    store = SessionStore(tmp_path / "graph-events.db")
    session_id = await store.create_session("coding")
    connection = _Connection(
        socket,
        cast(AgentLoop, _CompletingLoop()),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )
    await connection.run_prompt("index this")
    run = (await store.runs(session_id, 1))[0]

    await connection.send("graph_progress", {"phase": "parse", "done": 3, "total": 9})
    await connection.send("graph_status", {"state": "ready", "error": None})

    stored = [e.event_type for e in await store.run_events(run.id, after_sequence=-1)]
    assert "graph_progress" not in stored
    assert "graph_status" not in stored
    assert [e["type"] for e in socket.events][-2:] == ["graph_progress", "graph_status"]


@pytest.mark.asyncio
async def test_an_event_before_its_run_is_recorded_is_sent_not_stored(
    tmp_path, caplog
) -> None:
    """The next run's ID is reserved before its row exists; an event sent in
    between failed the run log's foreign key (B-117)."""

    socket = _RecordingSocket()
    store = SessionStore(tmp_path / "reserved.db")
    session_id = await store.create_session("coding")
    connection = _Connection(
        socket,
        cast(AgentLoop, _CompletingLoop()),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )
    await connection.run_prompt("first")
    reserved = connection.reserve_run_identity()

    with caplog.at_level("WARNING", logger="flow.cleanup"):
        await connection.send(
            "notification", {"level": "info", "title": "t", "message": "m"}
        )

    assert "run event persistence" not in caplog.text
    assert socket.events[-1]["type"] == "notification"
    assert await store.get_run(reserved) is None

    await connection.run_prompt("second")
    stored = await store.run_events(reserved, after_sequence=-1)
    assert stored and "notification" not in {e.event_type for e in stored}
