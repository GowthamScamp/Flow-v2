"""A message typed during a coding run, through the connection that carries it."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import cast

import pytest

from app.agent.events import ChatMessage, TurnEndEvent
from app.agent.loop import AgentLoop
from app.memory.db import SessionStore
from app.ws import _Connection


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def send_json(self, value: dict) -> None:
        self.events.append(value)


class _HoldingLoop:
    """A turn that stays open until released, reading what was typed as it ends."""

    def __init__(self) -> None:
        self.history: list[ChatMessage] = []
        self.context_summary = None
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.typed: list[str] = []
        self.read_while_running = True

    def set_recollections(self, _items) -> None:
        pass

    def steer(self, text: str) -> None:
        self.typed.append(text)

    def take_steering(self) -> list[str]:
        taken, self.typed = self.typed, []
        return taken

    def background_commands(self) -> list[str]:
        return []

    async def stop_background_commands(self) -> None:
        return None

    #: The coding run shares one step budget (batch 6).
    max_turns = 25
    steps_taken = 1

    async def run_turn(self, text, *, cancel=None, max_turns=None):
        self.history.append(ChatMessage(role="user", content=text))
        self.started.set()
        await self.release.wait()
        yield TurnEndEvent(stopped=False)

    def seal_failed_turn(self) -> None:
        pass


def _connection(store: SessionStore, session_id: str, loop: _HoldingLoop, mode: str):
    socket = _Socket()
    connection = _Connection(
        socket,
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        retain_history=True,
        audit_enabled=False,
        mode=mode,
    )
    return connection, socket


@pytest.mark.asyncio
async def test_a_coding_run_takes_it_and_reads_it_before_ending(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("coding")
    loop = _HoldingLoop()
    connection, _socket = _connection(store, session_id, loop, "coding")

    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert connection.steer_agent("one more thing")

    loop.started.clear()
    loop.release.set()
    await task

    assert [str(m.content) for m in loop.history] == ["start", "one more thing"]
    assert not connection.steer_agent("too late")


@pytest.mark.asyncio
async def test_nothing_is_taken_when_no_run_is_going(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("coding")
    connection, _socket = _connection(store, session_id, _HoldingLoop(), "coding")

    assert not connection.steer_agent("anyone there")


@pytest.mark.asyncio
async def test_a_chat_run_takes_it_too(tmp_path: Path) -> None:
    # 3.0 (ADR-062): Chat is steered at its next step, as Code is.
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")
    loop = _HoldingLoop()
    connection, _socket = _connection(store, session_id, loop, "chat")

    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert connection.steer_agent("hold on, use metric units")
    loop.started.clear()
    loop.release.set()
    await task

    assert [str(m.content) for m in loop.history] == [
        "start",
        "hold on, use metric units",
    ]


@pytest.mark.asyncio
async def test_the_window_is_told_when_its_message_was_taken(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")
    loop = _HoldingLoop()
    connection, socket = _connection(store, session_id, loop, "chat")

    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert await connection.accept_steering("and in French")
    loop.started.clear()
    loop.release.set()
    await task
    assert not await connection.accept_steering("too late")

    taken = [
        event["payload"]["text"]
        for event in socket.events
        if event.get("type") == "steer_accepted"
    ]
    assert taken == ["and in French"]


@pytest.mark.asyncio
async def test_a_window_that_reconnects_mid_run_still_sees_it(tmp_path: Path) -> None:
    # History is saved when the turn ends, so until then the run's replay log
    # is the only place a steered message is kept (PLAN.md D1).
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")
    loop = _HoldingLoop()
    connection, _socket = _connection(store, session_id, loop, "chat")

    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert await connection.accept_steering("and in French")
    run_id = connection._identity.run_id
    assert run_id is not None
    replayed = [
        event.payload["payload"]["text"]
        for event in await store.run_events(run_id)
        if event.event_type == "steer_accepted"
    ]
    loop.started.clear()
    loop.release.set()
    await task

    assert replayed == ["and in French"]


@pytest.mark.asyncio
async def test_a_stopped_run_says_what_it_never_read(tmp_path: Path) -> None:
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("coding")
    loop = _HoldingLoop()
    connection, socket = _connection(store, session_id, loop, "coding")

    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert connection.steer_agent("you will not read this")
    connection.stop()
    loop.release.set()
    await task

    said = [
        event["payload"]
        for event in socket.events
        if event.get("type") == "notification"
    ]
    assert any("you will not read this" in item["message"] for item in said)


@pytest.mark.asyncio
async def test_a_message_is_never_read_before_it_is_confirmed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The run went on while the confirmation was still being sent. "Read" came first,
    # found nothing waiting, and the message then waited in the window for good.
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")
    loop = _HoldingLoop()
    connection, socket = _connection(store, session_id, loop, "chat")
    send = connection.send
    held = asyncio.Event()

    async def slowly(event_type: str, payload: dict) -> None:
        if event_type == "steer_accepted":
            loop.release.set()
            await asyncio.wait([asyncio.create_task(held.wait())], timeout=0.2)
        await send(event_type, payload)

    monkeypatch.setattr(connection, "send", slowly)
    task = asyncio.create_task(connection.run_prompt("start"))
    await loop.started.wait()
    assert await connection.accept_steering("and in French")
    await task

    told = [
        event["type"]
        for event in socket.events
        if str(event.get("type")).startswith("steer_")
    ]
    assert told == ["steer_accepted", "steer_read"]
