"""Projects in the sidebar of every mode (the owner's review, 2026-10-30).

One set of projects is shared by Chat, Research and Coding. Each remembers the
mode it was made in, its conversations live only inside it, and the sidebar
can search projects by name.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from app.memory.db import _SCHEMA_VERSION, SessionStore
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


async def test_a_project_remembers_the_mode_it_was_made_in(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")

    research = await store.create_project("Black holes", origin_mode="research")
    coding = await store.create_project("Flow app", origin_mode="coding")
    plain = await store.create_project("Notes")

    assert (research.origin_mode, coding.origin_mode, plain.origin_mode) == (
        "research",
        "coding",
        "chat",
    )
    listed = {row.name: row.origin_mode for row in await store.projects()}
    assert listed == {"Black holes": "research", "Flow app": "coding", "Notes": "chat"}


async def test_projects_are_found_by_name_or_instructions(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    await store.create_project("Black holes", "Cite primary sources.")
    await store.create_project("Thesis", "Everything about black holes, in depth.")
    await store.create_project("Groceries")

    found = [row.name for row in await store.projects("black HOLES")]

    # A name match ranks ahead of an instructions match.
    assert found == ["Black holes", "Thesis"]
    assert [row.name for row in await store.projects("   ")] == [
        "Groceries",
        "Thesis",
        "Black holes",
    ]


async def test_a_typed_percent_or_underscore_is_not_a_wildcard(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    await store.create_project("100% done")
    await store.create_project("1000 done")
    await store.create_project("snake_case")
    await store.create_project("snakeXcase")

    assert [row.name for row in await store.projects("100%")] == ["100% done"]
    assert [row.name for row in await store.projects("e_c")] == ["snake_case"]


async def test_conversations_in_a_project_live_only_there(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    project = await store.create_project("Black holes", origin_mode="research")
    inside_chat = await store.create_session("chat", "Inside, chat")
    inside_research = await store.create_session("research", "Inside, research")
    outside = await store.create_session("chat", "Outside")
    await store.update_session(inside_chat, project_id=project.id)
    await store.update_session(inside_research, project_id=project.id)

    loose = {row.id for row in await store.sessions(in_project=False)}
    grouped = {row.id for row in await store.sessions(in_project=True)}
    mine = {row.id for row in await store.sessions(project_id=project.id)}

    assert loose == {outside}
    assert grouped == mine == {inside_chat, inside_research}
    row = await store.project(project.id)
    assert row is not None and row.session_count == 2


async def test_search_results_say_which_project_a_conversation_is_in(tmp_path) -> None:
    store = SessionStore(tmp_path / "code_chat.db")
    project = await store.create_project("Space")
    session_id = await store.create_session("chat", "Event horizons")
    await store.update_session(session_id, project_id=project.id)

    hits = await store.search("horizons")

    assert [(hit.session_id, hit.project_id) for hit in hits] == [
        (session_id, project.id)
    ]


async def test_projects_made_before_this_build_read_as_made_in_chat(tmp_path) -> None:
    path = tmp_path / "code_chat.db"
    store = SessionStore(path)
    project = await store.create_project("Old project")
    # A 2.1.3 database: schema 13, no origin column.
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("ALTER TABLE projects DROP COLUMN origin_mode")
        conn.execute("UPDATE schema_meta SET value='13' WHERE key='schema_version'")
        conn.execute("DELETE FROM session_migrations WHERE version = 14")

    reopened = SessionStore(path)

    row = await reopened.project(project.id)
    assert row is not None and row.origin_mode == "chat"
    with closing(sqlite3.connect(path)) as conn:
        version = conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()[0]
    assert version == str(_SCHEMA_VERSION)


def test_the_api_creates_lists_and_filters_projects(client: TestClient) -> None:
    created = client.post(
        "/api/v1/projects", json={"name": "Black holes", "origin_mode": "research"}
    )
    assert created.status_code == 201
    assert created.json()["origin_mode"] == "research"
    assert client.post(
        "/api/v1/projects", json={"name": "x", "origin_mode": "skeleton"}
    ).status_code in {400, 422}

    listed = client.get("/api/v1/projects", params={"q": "black"}).json()["projects"]
    assert [item["name"] for item in listed] == ["Black holes"]
    assert client.get("/api/v1/projects", params={"q": "nothing"}).json() == {
        "projects": []
    }
