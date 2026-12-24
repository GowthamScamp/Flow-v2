"""A conversation is named when its first prompt is accepted.

The title used to be written only once the first turn had finished, so a new
conversation sat in the sidebar as "(untitled)" for the whole of its first run.
"""

from __future__ import annotations

import asyncio
from typing import cast

import pytest

from app.agent.events import ChatMessage, TurnEndEvent
from app.agent.loop import AgentLoop
from app.memory.db import SessionStore
from app.settings import MemorySecretStore, SettingsService, SettingsStore
from app.ws import _Connection, _title_from_prompt


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def send_json(self, value: dict) -> None:
        self.events.append(value)


class _HoldingLoop:
    """A turn that stays open until released, like a long model run."""

    def take_steering(self) -> list[str]:
        return []

    def background_commands(self) -> list[str]:
        return []

    async def stop_background_commands(self) -> None:
        return None

    def __init__(self) -> None:
        self.history: list[ChatMessage] = []
        self.context_summary = None
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    def set_recollections(self, _items) -> None:
        pass

    #: The coding run shares one step budget (batch 6).
    max_turns = 25
    steps_taken = 1

    async def run_turn(self, text: str, *, cancel=None, max_turns=None):
        self.history.append(ChatMessage(role="user", content=text))
        self.started.set()
        await self.release.wait()
        yield TurnEndEvent(stopped=False)

    def seal_failed_turn(self) -> None:
        pass


async def _run_until_started(
    store: SessionStore,
    session_id: str,
    *,
    retain: bool,
    socket: _Socket | None = None,
):
    loop = _HoldingLoop()
    connection = _Connection(
        socket or _Socket(),
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        retain_history=retain,
        audit_enabled=False,
    )
    task = asyncio.create_task(
        connection.run_prompt("Fix the overdraft bug\n\nmore detail")
    )
    await loop.started.wait()
    return loop, task


@pytest.mark.asyncio
async def test_a_new_conversation_is_titled_while_its_first_run_is_still_going(
    tmp_path,
):
    store = SessionStore(tmp_path / "title.db")
    session_id = await store.create_session("coding")

    loop, task = await _run_until_started(store, session_id, retain=True)
    try:
        session = await store.get_session(session_id)
        assert session is not None and session.title == "Fix the overdraft bug"
    finally:
        loop.release.set()
        await task


def _titles(socket: _Socket) -> list[str]:
    return [
        event["payload"]["title"]
        for event in socket.events
        if event.get("type") == "session_title"
    ]


@pytest.mark.asyncio
async def test_the_open_window_hears_the_title_as_soon_as_it_is_written(tmp_path):
    # Only a model-written title used to be announced, so with those off the
    # top bar read "New task" through the whole first run while the sidebar,
    # which reloads from the store, already had the title.
    store = SessionStore(tmp_path / "announced.db")
    session_id = await store.create_session("chat")
    socket = _Socket()

    loop, task = await _run_until_started(store, session_id, retain=True, socket=socket)
    try:
        assert _titles(socket) == ["Fix the overdraft bug"]
    finally:
        loop.release.set()
        await task


@pytest.mark.asyncio
async def test_a_titled_conversation_is_not_renamed_or_announced_again(tmp_path):
    store = SessionStore(tmp_path / "renamed.db")
    session_id = await store.create_session("chat")
    await store.set_title(session_id, "My own name")
    socket = _Socket()

    loop, task = await _run_until_started(store, session_id, retain=True, socket=socket)
    loop.release.set()
    await task

    session = await store.get_session(session_id)
    assert session is not None and session.title == "My own name"
    assert _titles(socket) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("renamed", [True, False])
async def test_a_name_typed_while_the_model_thinks_of_one_stays(tmp_path, renamed):
    # The model takes seconds to suggest a title, just when people name a new
    # task. The suggestion was then saved over the name they had typed.
    store = SessionStore(tmp_path / "typed.db")
    session_id = await store.create_session("chat", title="Fix the overdraft bug")
    socket = _Socket()

    class _Suggesting:
        async def suggest_title(self, prompt: str, answer: str) -> str:
            if renamed:
                await store.set_title(session_id, "Bank work")
            return "Overdraft bug fix"

    settings = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    connection = _Connection(
        socket,
        cast(AgentLoop, _Suggesting()),
        store=store,
        session_id=session_id,
        settings_service=settings,
        audit_enabled=False,
    )
    await connection.suggest_title("Fix the overdraft bug")

    session = await store.get_session(session_id)
    assert session is not None
    assert session.title == ("Bank work" if renamed else "Overdraft bug fix")
    assert _titles(socket) == ([] if renamed else ["Overdraft bug fix"])


@pytest.mark.asyncio
async def test_a_private_run_leaves_the_conversation_untitled(tmp_path):
    store = SessionStore(tmp_path / "private-title.db")
    session_id = await store.create_session("coding")

    loop, task = await _run_until_started(store, session_id, retain=False)
    loop.release.set()
    await task

    session = await store.get_session(session_id)
    assert session is not None and session.title == ""


def test_the_title_is_the_first_line_of_the_prompt():
    assert (
        _title_from_prompt("\n  Explain this\n[BEGIN USER ATTACHMENT: a.txt]")
        == "Explain this"
    )
    assert len(_title_from_prompt("x" * 200)) == 80
