"""A history longer than one page: every conversation stays listed and openable.

The list answered from its newest 1,000 rows and the client asked for 50 of
them, so an older task could be neither found in "All tasks" nor opened.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.memory.db import SessionStore
from app.services import reset_services

_TOKEN = "test-local-auth-token"
_HEADERS = {"Authorization": f"Bearer {_TOKEN}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app.config as config_module
    from app.main import app

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", _TOKEN)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    reset_services()
    with TestClient(app, headers=_HEADERS) as test_client:
        yield test_client
    reset_services()


@pytest.fixture
def database(client, tmp_path) -> Path:
    client.get("/api/v1/sessions")  # The store makes its tables on first use.
    return tmp_path / "data" / "code_chat.db"


def _add_rows(
    path: Path, count: int, *, mode: str = "chat", start: float = 1_000.0
) -> list[str]:
    """``count`` rows, oldest first; every three share one time, as rows made
    together do on a coarse clock."""

    ids = [f"{mode}-{index:05d}" for index in range(count)]
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executemany(
            "INSERT INTO sessions (id, mode, title, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?)",
            [
                (row_id, mode, f"Task {row_id}", start + index // 3, start + index // 3)
                for index, row_id in enumerate(ids)
            ],
        )
    return ids


def _every_page(client: TestClient, **params: object) -> list[str]:
    seen: list[str] = []
    query = dict(params)
    while True:
        page = client.get("/api/v1/sessions", params=query).json()
        seen.extend(row["id"] for row in page["sessions"])
        if page["next_cursor"] is None:
            return seen
        query = {
            **params,
            "cursor": page["next_cursor"],
            "cursor_id": page["next_cursor_id"],
        }


def test_every_conversation_is_reached_once_however_long_the_history(
    client, database
) -> None:
    ids = _add_rows(database, 1_250)

    seen = _every_page(client, limit=200)

    assert len(seen) == len(set(seen))
    assert sorted(seen) == ids


def test_a_mode_is_filtered_before_the_page_is_cut(client, database) -> None:
    older = _add_rows(database, 5, mode="coding", start=10.0)
    _add_rows(database, 1_100, mode="chat")

    # Behind 1,100 newer Work tasks, Code's five were outside the window read.
    assert sorted(_every_page(client, mode="coding", limit=2)) == older


async def test_pages_split_between_rows_with_one_time(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    ids = _add_rows(tmp_path / "code_chat.db", 9)

    first = await store.sessions(4)
    rest = await store.sessions(20, before=(first[-1].updated_at, first[-1].id))

    assert [row.id for row in (*first, *rest)] == sorted(ids, reverse=True)


def test_one_conversation_can_be_read_without_its_messages(client, database) -> None:
    row_id = _add_rows(database, 1)[0]

    assert client.get(f"/api/v1/sessions/{row_id}").json()["history"] == []
    assert (
        "history" not in client.get(f"/api/v1/sessions/{row_id}?history=false").json()
    )
