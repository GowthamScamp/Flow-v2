"""Startup removes conversations that were created and never used.

A first prompt creates its session before it is sent; a send that failed in
between left an "(untitled)" conversation with nothing in it, forever.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from app.agent.events import ChatMessage
from app.attachments import AttachmentService
from app.memory.db import SessionStore


def _age(path, session_id: str, seconds: float) -> None:
    # `with sqlite3.connect(...)` commits but does not close; the connection
    # would be finalized later, inside some unrelated test.
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "UPDATE sessions SET created_at = created_at - ? WHERE id = ?",
            (seconds, session_id),
        )


@pytest.mark.asyncio
async def test_only_old_untitled_sessions_with_nothing_in_them_are_removed(tmp_path):
    path = tmp_path / "prune.db"
    store = SessionStore(path)

    orphan = await store.create_session("coding")
    recent = await store.create_session("coding")
    titled = await store.create_session("chat", title="Kept on purpose")
    talked = await store.create_session("chat")
    await store.append_many(talked, [ChatMessage(role="user", content="hello")])
    private = await store.create_session("chat")
    await store.create_run(
        private, "run-1", "turn-1", {"mode": "chat"}, retain_history=False
    )

    for session_id in (orphan, titled, talked, private):
        _age(path, session_id, 7_200)

    removed = await store.prune_empty_sessions(older_than_seconds=3_600)

    assert removed == 1
    assert await store.get_session(orphan) is None
    for kept in (recent, titled, talked, private):
        assert await store.get_session(kept) is not None


@pytest.mark.asyncio
async def test_a_task_with_a_file_attached_is_not_empty(tmp_path):
    """The prompt it was attached to waits in the window, under the task's id."""

    path = tmp_path / "prune.db"
    store = SessionStore(path)
    waiting = await store.create_session("chat")
    files = AttachmentService(store, tmp_path / "attachments")
    row = await files.add(filename="notes.txt", data=b"notes", session_id=waiting)
    _age(path, waiting, 7_200)

    assert await store.prune_empty_sessions(older_than_seconds=3_600) == 0
    assert await store.get_session(waiting) is not None
    assert await store.attachment(row.id) is not None

    # With the file taken off again, nothing is left to keep it for.
    await store.delete_attachment(row.id)
    assert await store.prune_empty_sessions(older_than_seconds=3_600) == 1
