"""
Phase 9 exit criteria: memory.

* **Short-term** — sessions and messages round-trip through SQLite with their
  tool-call pairing intact, so a restored conversation is still wire-valid.
* **Session restore** — reconnecting with a session id replays the conversation
  and the loop continues it rather than starting over.
* **Long-term** — the vector seam accepts writes and returns recollections; the
  no-op fallback (the default) degrades to "no hits", never an error.
"""

from __future__ import annotations

import asyncio
import sqlite3
import warnings

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.agent.events import ChatMessage, ToolCall  # noqa: E402
from app.memory.db import SessionStore  # noqa: E402
from app.memory.vector import DisabledVectorStore, Recollection  # noqa: E402


@pytest.fixture
def store(tmp_path) -> SessionStore:
    return SessionStore(tmp_path / "test.db")


def test_schema_migrates_legacy_citation_rows_without_data_loss(tmp_path):
    path = tmp_path / "legacy-citations.db"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE citations ("
            "id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, source_id TEXT NOT NULL, "
            "note_id TEXT, locator TEXT, claim_text TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO citations "
            "(id, artifact_id, source_id, note_id, locator, claim_text) "
            "VALUES ('legacy', 'artifact', 'source', NULL, '[1]', 'claim')"
        )

    SessionStore(path)

    with sqlite3.connect(path) as conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(citations)")}
        row = conn.execute(
            "SELECT id, citation_number, claim_text FROM citations"
        ).fetchone()
    assert "citation_number" in columns
    assert row == ("legacy", 0, "claim")


# ---- SQLite: sessions + messages -------------------------------------------


@pytest.mark.asyncio
async def test_session_and_messages_round_trip(store):
    sid = await store.create_session("coding", title="fix the bug")

    await store.append(sid, ChatMessage(role="user", content="fix it"))
    await store.append(
        sid,
        ChatMessage(
            role="assistant",
            content="on it",
            tool_calls=[ToolCall(id="c1", name="read_file", arguments='{"file_path":"a.py"}')],
        ),
    )
    await store.append(
        sid, ChatMessage(role="tool", content="file contents", tool_call_id="c1", name="read_file")
    )

    restored = await store.messages(sid)
    assert [m.role for m in restored] == ["user", "assistant", "tool"]
    assert restored[1].tool_calls[0].name == "read_file"
    assert restored[1].tool_calls[0].arguments == '{"file_path":"a.py"}'
    assert restored[2].tool_call_id == "c1"


@pytest.mark.asyncio
async def test_backend_startup_reconciles_incomplete_runs(store):
    session_id = await store.create_session("coding", title="Interrupted")
    await store.create_run(session_id, "run-active", "turn-active")
    await store.update_run_status("run-active", "awaiting_approval")

    assert await store.interrupt_incomplete_runs() == 1
    row = await store.get_run("run-active")

    assert row is not None
    assert row.status == "failed"
    assert row.outcome == "interrupted"
    assert row.error_code == "backend_restarted"
    assert row.completed_at is not None
    assert await store.interrupt_incomplete_runs() == 0


@pytest.mark.asyncio
async def test_restored_history_keeps_the_pairing_invariant(store):
    """The pairing the loop guarantees must survive a save/load cycle — a tool
    message still directly follows the assistant that requested it."""
    sid = await store.create_session("coding")
    await store.append_many(
        sid,
        [
            ChatMessage(role="user", content="go"),
            ChatMessage(
                role="assistant", tool_calls=[ToolCall(id="x1", name="echo", arguments="{}")]
            ),
            ChatMessage(role="tool", content="ok", tool_call_id="x1", name="echo"),
        ],
    )

    restored = await store.messages(sid)
    for i, m in enumerate(restored):
        if m.role == "tool":
            prev = restored[i - 1]
            assert prev.role == "assistant"
            assert any(tc.id == m.tool_call_id for tc in prev.tool_calls)


@pytest.mark.asyncio
async def test_messages_keep_their_order(store):
    sid = await store.create_session("skeleton")
    await store.append_many(
        sid, [ChatMessage(role="user", content=str(i)) for i in range(12)]
    )
    assert [m.content for m in await store.messages(sid)] == [str(i) for i in range(12)]


@pytest.mark.asyncio
async def test_sessions_list_is_newest_first_and_counts_messages(store):
    first = await store.create_session("coding", title="older")
    second = await store.create_session("research", title="newer")
    await store.append(second, ChatMessage(role="user", content="hi"))

    rows = await store.sessions()
    assert rows[0].id == second, "most recently updated first"
    assert rows[0].message_count == 1
    assert {r.id for r in rows} == {first, second}


@pytest.mark.asyncio
async def test_delete_removes_the_session_and_its_messages(store):
    sid = await store.create_session("coding")
    await store.append(sid, ChatMessage(role="user", content="hi"))

    await store.delete(sid)
    assert await store.get_session(sid) is None
    assert await store.messages(sid) == []


@pytest.mark.asyncio
async def test_unknown_session_reads_empty(store):
    assert await store.get_session("nope") is None
    assert await store.messages("nope") == []


@pytest.mark.asyncio
async def test_research_records_round_trip_refresh_and_enforce_provenance(store):
    sid = await store.create_session("research", title="grounded research")
    other_sid = await store.create_session("research", title="other")

    source = await store.upsert_research_source(
        "source-1",
        sid,
        run_id="run-1",
        url="https://example.com/paper",
        title="Paper",
        status="fetched",
        metadata={"author": "Ada"},
        content_hash="source-hash",
        retrieved_at=10.0,
    )
    # Refreshes are URL-idempotent and retain the original source ID so child
    # document and note records cannot be orphaned by a new fetch-generated ID.
    refreshed = await store.upsert_research_source(
        "source-new-id",
        sid,
        run_id="run-2",
        url=source.url,
        title="Paper (updated)",
        status="fetched",
        metadata={"author": "Ada", "edition": 2},
        content_hash="source-hash-2",
        retrieved_at=20.0,
    )
    assert refreshed.id == source.id == "source-1"
    assert refreshed.title == "Paper (updated)"
    assert (await store.research_sources(sid))[0].metadata["edition"] == 2

    document = await store.upsert_research_document(
        "document-1",
        source.id,
        media_type="text/plain",
        content="Grounded source text",
    )
    assert len(document.content_hash) == 64
    assert (await store.research_document(document.id)).content == "Grounded source text"
    with pytest.raises(ValueError, match="hash"):
        await store.upsert_research_document(
            "document-bad",
            source.id,
            media_type="text/plain",
            content="tampered",
            content_hash="0" * 64,
        )

    note = await store.upsert_research_note(
        "note-1",
        sid,
        run_id="run-2",
        source_id=source.id,
        question="What happened?",
        excerpt="Grounded source text",
        note="The source supports the finding.",
    )
    updated = await store.upsert_research_note(
        note.id,
        sid,
        run_id="run-3",
        source_id=source.id,
        question="What happened?",
        excerpt="Grounded source text",
        note="Updated finding.",
    )
    assert updated.created_at == note.created_at
    assert (await store.research_notes(sid, question="What happened?"))[0].note == (
        "Updated finding."
    )
    with pytest.raises(ValueError, match="same session"):
        await store.upsert_research_note(
            "cross-session-note",
            other_sid,
            source_id=source.id,
            excerpt="Grounded source text",
            note="Must be rejected",
        )


@pytest.mark.asyncio
async def test_research_source_and_session_deletes_cascade(store):
    sid = await store.create_session("research")
    source = await store.upsert_research_source(
        "source-cascade",
        sid,
        url="https://example.com/cascade",
        status="fetched",
    )
    document = await store.upsert_research_document(
        "document-cascade",
        source.id,
        media_type="text/plain",
        content="evidence",
    )
    note = await store.upsert_research_note(
        "note-cascade",
        sid,
        source_id=source.id,
        excerpt="evidence",
        note="finding",
    )

    assert await store.delete_research_source(source.id) is True
    assert await store.research_document(document.id) is None
    assert await store.research_note(note.id) is None
    assert await store.delete_research_source(source.id) is False

    source = await store.upsert_research_source(
        "source-session-cascade",
        sid,
        url="https://example.com/session-cascade",
        status="fetched",
    )
    await store.upsert_research_document(
        "document-session-cascade",
        source.id,
        media_type="text/plain",
        content="evidence",
    )
    await store.delete(sid)
    assert await store.research_source(source.id) is None
    assert await store.research_document("document-session-cascade") is None


@pytest.mark.asyncio
async def test_run_start_refreshes_retention_activity_and_artifact_ids_are_session_owned(store):
    first = await store.create_session("research")
    before = await store.get_session(first)
    assert before is not None
    await asyncio.sleep(0.01)
    await store.create_run(first, "run-activity", "turn-activity")

    active = await store.get_session(first)
    assert active is not None
    assert active.updated_at > before.updated_at
    removed = await store.prune_older_than((before.updated_at + active.updated_at) / 2)
    assert first not in removed

    second = await store.create_session("research")
    await store.upsert_artifact(
        "owned-artifact",
        first,
        run_id="run-activity",
        kind="report",
        title="Owned",
        content="original",
    )
    with pytest.raises(ValueError, match="another session"):
        await store.upsert_artifact(
            "owned-artifact",
            second,
            run_id=None,
            kind="report",
            title="Hijack",
            content="overwritten",
        )
    artifact = await store.artifact("owned-artifact")
    assert artifact is not None
    assert artifact.session_id == first
    assert artifact.content == "original"


@pytest.mark.asyncio
async def test_structured_citations_validate_session_and_note_provenance(store):
    session_id = await store.create_session("research")
    other_session_id = await store.create_session("research")
    source = await store.upsert_research_source(
        "citation-source",
        session_id,
        url="https://example.com/evidence",
        status="fetched",
    )
    other_source = await store.upsert_research_source(
        "other-citation-source",
        other_session_id,
        url="https://example.net/evidence",
        status="fetched",
    )
    note = await store.upsert_research_note(
        "citation-note",
        session_id,
        source_id=source.id,
        excerpt="supporting excerpt",
        note="supported claim",
    )
    artifact = await store.upsert_artifact(
        "citation-report",
        session_id,
        run_id="citation-run",
        kind="report",
        title="Cited report",
        content="Supported claim [1].",
    )

    rows = await store.replace_citations(
        artifact.id,
        [
            {
                "id": "citation-1",
                "source_id": source.id,
                "note_id": note.id,
                "citation_number": 1,
                "locator": "[1]",
                "claim_text": "Supported claim.",
            }
        ],
    )
    assert rows == await store.citations(artifact.id)
    assert rows[0].source_id == source.id

    with pytest.raises(ValueError, match="report's session"):
        await store.replace_citations(
            artifact.id,
            [
                {
                    "source_id": other_source.id,
                    "citation_number": 1,
                    "claim_text": "Cross-session claim",
                }
            ],
        )
    assert await store.citations(artifact.id) == rows


# ---- The vector seam --------------------------------------------------------


@pytest.mark.asyncio
async def test_disabled_vector_store_is_an_explicit_opt_out():
    """The default long-term store accepts writes and finds nothing — a degraded
    experience, never a broken one."""
    v = DisabledVectorStore()
    await v.remember("something worth knowing", {"session_id": "s1"})
    assert await v.recall("anything") == []
    assert v.name == "disabled"
    assert (await v.health())["enabled"] is False


def test_recollection_carries_its_source():
    r = Recollection(text="a fact", metadata={"session_id": "s1"}, distance=0.2)
    assert r.metadata["session_id"] == "s1"
    assert r.distance == 0.2


def test_build_vector_store_can_be_explicitly_disabled(monkeypatch):
    """Vector memory is opt-in and disabled mode never initializes FastEmbed or Qdrant."""
    import app.config as config_module
    from app.memory.vector import DisabledVectorStore as DVS
    from app.memory.vector import build_vector_store

    # Config is a frozen dataclass, so swap the whole instance rather than a field.
    monkeypatch.delenv("ENABLE_VECTOR_MEMORY", raising=False)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    assert isinstance(build_vector_store(enabled=False), DVS)


def test_vector_memory_has_no_environment_database_switch(monkeypatch):
    import app.config as config_module

    monkeypatch.setenv("ENABLE_VECTOR_MEMORY", "1")
    assert not hasattr(config_module.load_config(), "enable_vector_memory")


# ---- Session restore over the WebSocket ------------------------------------


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    """Point the app's storage at a temp DB so tests never touch real data.

    ``Config`` is frozen, so we rebuild it from a patched environment and swap the
    single module-level instance. Call sites read ``config_module.config`` at call
    time, so this one patch is enough.
    """
    import app.config as config_module

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    return tmp_path


def _new_session(client, mode: str = "skeleton") -> str:
    """Create a session the way the workbench does, before opening the socket."""
    created = client.post("/api/v1/sessions", json={"mode": mode})
    assert created.status_code == 201
    return created.json()["id"]


def _drain(ws) -> None:
    while ws.receive_json()["type"] != "run_completed":
        pass


def test_ws_creates_a_session_and_persists_the_turn(isolated_db):
    from app.main import app

    client = TestClient(app)
    session_id = _new_session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ready = ws.receive_json()
        assert ready["session_id"] == session_id
        assert ready["payload"]["history"] == [], "a new session has nothing to replay"

        ws.send_json({"type": "prompt", "text": "remember this"})
        _drain(ws)

    # The conversation survived the socket closing.
    listed = client.get("/api/v1/sessions").json()["sessions"]
    row = next(s for s in listed if s["id"] == session_id)
    assert row["message_count"] > 0
    assert row["title"] == "remember this", "the first prompt titles the session"


def test_ws_resumes_a_session_and_replays_its_history(isolated_db):
    from app.main import app

    client = TestClient(app)
    session_id = _new_session(client)

    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "prompt", "text": "first message"})
        _drain(ws)

    # Reconnect to the same session: the server replays what was said.
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ready = ws.receive_json()
        assert ready["session_id"] == session_id
        history = ready["payload"]["history"]
        assert any(
            m["role"] == "user" and m["content"] == "first message" for m in history
        ), "the restored conversation comes back"
        assert all(m["role"] != "system" for m in history), "the prompt isn't replayed to the UI"

        # And the loop continues that conversation rather than starting fresh.
        ws.send_json({"type": "prompt", "text": "second message"})
        _drain(ws)

    stored = client.get("/api/v1/sessions").json()["sessions"]
    row = next(s for s in stored if s["id"] == session_id)
    assert row["message_count"] >= 4, "both turns are in one session"


def test_restored_wire_carries_tool_call_ids_and_args():
    """Restored history must include `tool_call_id` and the call `arguments`.

    Without the id the UI can only pair a result to its call by tool *name*,
    which silently mis-attributes results whenever the same tool runs twice — the
    normal case for a coding agent. Without the arguments the restored card shows
    a bare `read_file()`, so the mistake is invisible. Both fields are load-bearing
    for transcript correctness, not cosmetics.
    """
    from app.ws import _message_to_wire

    assistant = _message_to_wire(
        ChatMessage(
            role="assistant",
            tool_calls=[
                ToolCall(id="c1", name="read_file", arguments='{"file_path":"a.py"}'),
                ToolCall(id="c2", name="read_file", arguments='{"file_path":"b.py"}'),
            ],
        )
    )
    assert [tc["id"] for tc in assistant["tool_calls"]] == ["c1", "c2"]
    assert assistant["tool_calls"][1]["arguments"] == '{"file_path":"b.py"}'

    result = _message_to_wire(
        ChatMessage(role="tool", content="b contents", tool_call_id="c2", name="read_file")
    )
    assert result["tool_call_id"] == "c2", "the result must name the call it answers"


def test_ws_unknown_session_id_is_refused(isolated_db):
    """An id the server does not know is an error, not a silent new conversation.

    Sessions are created over REST before the socket opens, so an unknown id
    means the client is out of sync. Quietly substituting a fresh session — what
    the retired legacy socket did — would leave the transcript on screen while
    the model saw none of it.
    """
    from app.main import app

    client = TestClient(app)
    with client.websocket_connect("/api/v2/ws?session_id=does-not-exist") as ws:
        event = ws.receive_json()
        assert event["type"] == "error"
        assert event["payload"]["code"] == "session_not_found"


def test_sessions_endpoint_lists_and_deletes(isolated_db):
    from app.main import app

    client = TestClient(app)
    session_id = _new_session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "prompt", "text": "a question"})
        _drain(ws)

    listed = lambda: client.get("/api/v1/sessions").json()["sessions"]
    assert any(s["id"] == session_id for s in listed())

    assert client.delete(f"/api/v1/sessions/{session_id}").status_code == 200
    assert not any(s["id"] == session_id for s in listed())
    assert client.delete(f"/api/v1/sessions/{session_id}").status_code == 404
