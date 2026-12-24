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
from contextlib import closing

import pytest

warnings.filterwarnings("ignore", category=DeprecationWarning)

from starlette.testclient import TestClient  # noqa: E402

from app.agent.events import ChatMessage, ToolCall  # noqa: E402
from app.memory.db import _SCHEMA_VERSION, SessionStore, SessionStoreError  # noqa: E402
from app.memory.vector import DisabledVectorStore, Recollection  # noqa: E402


@pytest.fixture
def store(tmp_path) -> SessionStore:
    return SessionStore(tmp_path / "test.db")


def test_schema_migrates_legacy_citation_rows_without_data_loss(tmp_path):
    path = tmp_path / "legacy-citations.db"
    with closing(sqlite3.connect(path)) as conn, conn:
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

    with closing(sqlite3.connect(path)) as conn, conn:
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
            tool_calls=[
                ToolCall(id="c1", name="read_file", arguments='{"file_path":"a.py"}')
            ],
        ),
    )
    await store.append(
        sid,
        ChatMessage(
            role="tool", content="file contents", tool_call_id="c1", name="read_file"
        ),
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
async def test_non_retained_run_is_replayable_only_while_active(store):
    session_id = await store.create_session("coding", title="Private")
    await store.create_run(
        session_id,
        "run-private",
        "turn-private",
        {"mode": "coding", "workspace": {"path": "sensitive"}},
        retain_history=False,
    )
    await store.append_run_event(
        "run-private",
        0,
        "message_delta",
        {"payload": {"delta": "sensitive answer"}},
        1.0,
    )

    active = await store.get_run("run-private")
    assert active is not None
    assert active.snapshot is not None
    assert len(await store.run_events("run-private", after_sequence=-1)) == 1

    await store.finish_run(
        "run-private",
        status="completed",
        outcome="success",
        usage={"total_tokens": 3},
    )

    completed = await store.get_run("run-private")
    assert completed is not None
    assert completed.status == "completed"
    assert completed.usage == {"total_tokens": 3}
    assert completed.snapshot is None
    assert await store.run_events("run-private", after_sequence=-1) == []

    # A delayed sender must not recreate private history after completion.
    await store.append_run_event(
        "run-private",
        1,
        "run_completed",
        {"payload": {"status": "completed"}},
        2.0,
    )
    assert await store.run_events("run-private", after_sequence=-1) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["failed", "cancelled"])
async def test_non_retained_terminal_outcomes_purge_content(store, status):
    session_id = await store.create_session("coding")
    run_id = f"run-{status}"
    await store.create_run(
        session_id,
        run_id,
        f"turn-{status}",
        {"private": "snapshot"},
        retain_history=False,
    )
    await store.append_run_event(run_id, 0, "thinking_delta", {"secret": "text"}, 1.0)

    await store.finish_run(run_id, status=status, outcome=status, error_code="stopped")

    row = await store.get_run(run_id)
    assert row is not None
    assert row.status == status
    assert row.snapshot is None
    assert await store.run_events(run_id, after_sequence=-1) == []


@pytest.mark.asyncio
async def test_non_retained_run_purges_every_run_owned_content_table(store):
    session_id = await store.create_session("research", title="Private research")
    run_id = "private-content-run"
    await store.create_run(
        session_id,
        run_id,
        "private-content-turn",
        {"prompt": "sensitive"},
        retain_history=False,
    )
    await store.append_run_event(
        run_id, 0, "message_delta", {"payload": {"delta": "sensitive"}}, 1.0
    )
    await store.save_plan(
        session_id, run_id, [{"text": "private plan", "status": "done"}]
    )
    await store.record_approval(
        "private-approval",
        session_id,
        run_id=run_id,
        turn_id="private-content-turn",
        tool_call_id="private-call",
        kind="write",
        summary="private approval detail",
        decision="approved",
    )
    await store.upsert_artifact(
        "private-artifact",
        session_id,
        run_id=run_id,
        kind="report",
        title="Private report",
        content="private report body",
    )
    source = await store.upsert_research_source(
        "private-source",
        session_id,
        run_id=run_id,
        url="https://example.com/private",
        title="Private source",
        status="fetched",
    )
    await store.upsert_research_document(
        "private-document",
        source.id,
        media_type="text/plain",
        content="private fetched body",
    )
    note = await store.upsert_research_note(
        "private-note",
        session_id,
        run_id=run_id,
        source_id=source.id,
        question="private question",
        excerpt="private excerpt",
        note="private note",
    )
    await store.replace_citations(
        "private-artifact",
        [
            {
                "id": "private-citation",
                "source_id": source.id,
                "note_id": note.id,
                "citation_number": 1,
                "claim_text": "private claim",
            }
        ],
    )

    await store.finish_run(run_id, status="completed", outcome="success")

    row = await store.get_run(run_id)
    assert row is not None
    assert row.status == "completed"
    assert row.snapshot is None
    assert await store.run_events(run_id, after_sequence=-1) == []
    assert await store.artifact("private-artifact") is None
    assert await store.research_note("private-note") is None
    assert await store.research_source("private-source") is None
    assert await store.research_document("private-document") is None
    with closing(sqlite3.connect(store._path)) as connection, connection:
        for table in ("plans", "approvals", "artifacts", "research_notes"):
            assert (
                connection.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE run_id=?", (run_id,)
                ).fetchone()[0]
                == 0
            )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM citations WHERE id='private-citation'"
            ).fetchone()[0]
            == 0
        )


@pytest.mark.asyncio
async def test_startup_purges_interrupted_non_retained_run(store):
    session_id = await store.create_session("coding")
    await store.create_run(
        session_id,
        "run-interrupted-private",
        "turn-interrupted-private",
        {"private": "snapshot"},
        retain_history=False,
    )
    await store.append_run_event(
        "run-interrupted-private", 0, "tool_output", {"private": "output"}, 1.0
    )

    assert await store.interrupt_incomplete_runs() == 1

    row = await store.get_run("run-interrupted-private")
    assert row is not None
    assert row.status == "failed"
    assert row.error_code == "backend_restarted"
    assert row.snapshot is None
    assert await store.run_events("run-interrupted-private", after_sequence=-1) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("pre_crash_status", ["cancelled", "unexpected-state"])
async def test_startup_reconciles_every_incomplete_status(store, pre_crash_status):
    session_id = await store.create_session("coding")
    run_id = f"run-incomplete-{pre_crash_status}"
    await store.create_run(
        session_id,
        run_id,
        "turn-incomplete",
        {"private": "snapshot"},
        retain_history=False,
    )
    assert await store.update_run_status(run_id, pre_crash_status)
    await store.append_run_event(run_id, 0, "run_state", {"private": "event"}, 1.0)

    assert await store.interrupt_incomplete_runs() == 1

    row = await store.get_run(run_id)
    assert row is not None
    assert row.status == "failed"
    assert row.outcome == "interrupted"
    assert row.error_code == "backend_restarted"
    assert row.completed_at is not None
    assert row.snapshot is None
    assert await store.run_events(run_id, after_sequence=-1) == []


@pytest.mark.asyncio
async def test_finishing_a_missing_or_already_terminal_run_fails_closed(store):
    session_id = await store.create_session("coding")
    await store.create_run(session_id, "once", "turn-once")
    await store.finish_run("once", status="completed", outcome="success")

    with pytest.raises(SessionStoreError):
        await store.finish_run("once", status="completed", outcome="success")
    with pytest.raises(SessionStoreError):
        await store.finish_run("missing", status="completed", outcome="success")


@pytest.mark.asyncio
async def test_retained_run_keeps_snapshot_and_replay_events(store):
    session_id = await store.create_session("coding")
    await store.create_run(
        session_id, "run-retained", "turn-retained", {"mode": "coding"}
    )
    await store.append_run_event(
        "run-retained", 0, "message_delta", {"payload": {"delta": "answer"}}, 1.0
    )
    await store.finish_run("run-retained", status="completed", outcome="success")

    row = await store.get_run("run-retained")
    assert row is not None
    assert row.snapshot == {"mode": "coding"}
    assert len(await store.run_events("run-retained", after_sequence=-1)) == 1


@pytest.mark.asyncio
async def test_scrub_refuses_to_destroy_retained_history(store):
    session_id = await store.create_session("coding")
    await store.create_run(session_id, "retained-scrub", "turn", {"kept": True})
    await store.append_run_event(
        "retained-scrub", 0, "message_delta", {"payload": {"delta": "kept"}}, 1.0
    )

    with pytest.raises(SessionStoreError):
        await store.scrub_run_content("retained-scrub")

    row = await store.get_run("retained-scrub")
    assert row is not None and row.snapshot == {"kept": True}
    assert len(await store.run_events("retained-scrub", after_sequence=-1)) == 1


@pytest.mark.asyncio
async def test_startup_repairs_already_terminal_private_content(store):
    session_id = await store.create_session("coding")
    await store.create_run(
        session_id,
        "terminal-private",
        "turn",
        {"private": "snapshot"},
        retain_history=False,
    )
    await store.append_run_event(
        "terminal-private", 0, "message_delta", {"private": "event"}, 1.0
    )
    # Simulate a process that committed terminal metadata but died before the
    # content scrub from an older build.
    with closing(sqlite3.connect(store._path)) as connection, connection:
        connection.execute(
            "UPDATE runs SET status='completed', completed_at=2, outcome='success' "
            "WHERE id='terminal-private'"
        )

    assert await store.interrupt_incomplete_runs() == 0
    row = await store.get_run("terminal-private")
    assert row is not None and row.completed_at == 2
    assert row.snapshot is None
    assert await store.run_events("terminal-private", after_sequence=-1) == []


@pytest.mark.asyncio
async def test_private_purge_preserves_sources_referenced_by_retained_history(store):
    session_id = await store.create_session("research")
    await store.create_run(
        session_id,
        "private-source-run",
        "private-turn",
        retain_history=False,
    )
    await store.create_run(session_id, "retained-report-run", "retained-turn")
    source = await store.upsert_research_source(
        "shared-source",
        session_id,
        run_id="private-source-run",
        url="https://example.com/shared",
        title="Shared source",
        status="fetched",
    )
    await store.upsert_research_document(
        "shared-document",
        source.id,
        media_type="text/plain",
        content="retained evidence",
    )
    await store.upsert_artifact(
        "retained-report",
        session_id,
        run_id="retained-report-run",
        kind="report",
        title="Retained report",
        content="Claim [1]",
    )
    await store.replace_citations(
        "retained-report",
        [
            {
                "id": "retained-citation",
                "source_id": source.id,
                "citation_number": 1,
                "claim_text": "Claim",
            }
        ],
    )

    await store.finish_run("private-source-run", status="completed", outcome="success")

    surviving = await store.research_source(source.id)
    assert surviving is not None
    assert surviving.run_id is None
    assert await store.research_document("shared-document") is not None
    assert await store.artifact("retained-report") is not None
    assert len(await store.citations("retained-report")) == 1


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
                role="assistant",
                tool_calls=[ToolCall(id="x1", name="echo", arguments="{}")],
            ),
            ChatMessage(role="tool", content="ok", tool_call_id="x1", name="echo"),
        ],
    )

    restored = await store.messages(sid)
    assert [m.role for m in restored] == ["user", "assistant", "tool"]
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
    assert (
        await store.research_document(document.id)
    ).content == "Grounded source text"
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
async def test_run_start_refreshes_retention_and_session_owned_artifacts(
    store,
):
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
    """Disabled semantic memory never initializes FastEmbed or Qdrant."""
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


@pytest.mark.usefixtures("scripted_headless")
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


@pytest.mark.usefixtures("scripted_headless")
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
        assert all(m["role"] != "system" for m in history), (
            "the prompt isn't replayed to the UI"
        )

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
    from app.transcript_wire import message_wire

    assistant = message_wire(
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

    result = message_wire(
        ChatMessage(
            role="tool", content="b contents", tool_call_id="c2", name="read_file"
        )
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


def test_ws_client_leaving_during_setup_is_not_a_storage_error(
    isolated_db, monkeypatch, caplog
):
    """The desktop's startup check opens a socket and closes it at once.

    The server's reply then hit a closed socket. That disconnect was caught as
    "session storage could not be opened" on every launch, and the error reply
    that followed raised again, outside any handler.
    """
    from fastapi import WebSocketDisconnect

    from app.main import app
    from app.memory.db import SessionStore

    async def gone(self, session_id):
        raise WebSocketDisconnect(code=1006)

    monkeypatch.setattr(SessionStore, "get_session", gone)
    client = TestClient(app)
    with (
        caplog.at_level("ERROR"),
        client.websocket_connect("/api/v2/ws?session_id=any") as ws,
        pytest.raises(WebSocketDisconnect),
    ):
        ws.receive_json()
    assert "session storage could not be opened" not in caplog.text


@pytest.mark.usefixtures("scripted_headless")
def test_sessions_endpoint_lists_and_deletes(isolated_db):
    from app.main import app

    client = TestClient(app)
    session_id = _new_session(client)
    with client.websocket_connect(f"/api/v2/ws?session_id={session_id}") as ws:
        ws.receive_json()
        ws.send_json({"type": "prompt", "text": "a question"})
        _drain(ws)

    def listed():
        return client.get("/api/v1/sessions").json()["sessions"]

    assert any(s["id"] == session_id for s in listed())

    assert client.delete(f"/api/v1/sessions/{session_id}").status_code == 200
    assert not any(s["id"] == session_id for s in listed())
    assert client.delete(f"/api/v1/sessions/{session_id}").status_code == 404


# -- forward-compatibility fence ---------------------------------------------
#
# The store stamps `schema_meta.schema_version` on every boot but nothing ever
# read it back, so an older build opening a newer database proceeded in silence:
# `CREATE TABLE IF NOT EXISTS` no-ops, columns it does not know about are
# ignored, and writes land against a schema it cannot interpret. That is a
# data-corruption path opened by any downgrade or side-by-side install, and it
# guards the transcripts -- the data a user would actually mourn.
# `settings/store.py` has fenced this from the start; this store had not.


def _stamp_version(path, version: int) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            (
                "INSERT OR REPLACE INTO schema_meta "
                "(key, value) VALUES ('schema_version', "
                "?)"
            ),
            (str(version),),
        )


def _stamped_version(path) -> str:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()[0]


def test_refuses_a_database_written_by_a_newer_build(tmp_path):
    path = tmp_path / "from-the-future.db"
    SessionStore(path)
    _stamp_version(path, _SCHEMA_VERSION + 1)

    with pytest.raises(SessionStoreError) as excinfo:
        SessionStore(path)

    # The message has to name both numbers: "please upgrade" is useless to a
    # user who cannot tell which side is ahead.
    message = str(excinfo.value)
    assert str(_SCHEMA_VERSION + 1) in message
    assert str(_SCHEMA_VERSION) in message


def test_still_opens_its_own_and_older_databases(tmp_path):
    # The fence must be strictly one-directional. An older database is the
    # ordinary upgrade path and has to keep migrating, and a database with no
    # stamp at all is every pre-`schema_meta` install in the wild.
    current = tmp_path / "current.db"
    SessionStore(current)
    SessionStore(current)  # reopening its own database is not an error

    older = tmp_path / "older.db"
    SessionStore(older)
    _stamp_version(older, 1)
    SessionStore(older)
    assert _stamped_version(older) == str(_SCHEMA_VERSION)

    unstamped = tmp_path / "unstamped.db"
    SessionStore(unstamped)
    with closing(sqlite3.connect(unstamped)) as conn, conn:
        conn.execute("DELETE FROM schema_meta WHERE key = 'schema_version'")
    SessionStore(unstamped)
    assert _stamped_version(unstamped) == str(_SCHEMA_VERSION)


def test_v5_run_schema_migrates_with_retention_enabled(tmp_path):
    path = tmp_path / "v5-runs.db"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO schema_meta (key, value) VALUES ('schema_version', '5')"
        )
        conn.execute(
            "CREATE TABLE sessions (id TEXT PRIMARY KEY, mode TEXT NOT NULL, "
            "title TEXT NOT NULL DEFAULT '', "
            "created_at REAL NOT NULL, updated_at "
            "REAL NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE runs (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
            "turn_id TEXT NOT NULL, status TEXT NOT NULL, started_at REAL NOT NULL, "
            "completed_at REAL, outcome TEXT, error_code TEXT, usage_json TEXT, "
            "snapshot_json TEXT)"
        )
        conn.execute(
            "INSERT INTO sessions (id, mode, title, created_at, updated_at) "
            "VALUES ('session', 'coding', '', 1, 1)"
        )
        conn.execute(
            "INSERT INTO runs (id, session_id, "
            "turn_id, status, started_at, "
            "snapshot_json) "
            "VALUES ('existing-run', 'session', "
            "'turn', 'completed', 1, "
            '\'{"mode":"coding"}\')'
        )

    migrated = SessionStore(path)

    with closing(sqlite3.connect(path)) as conn, conn:
        columns = {row[1] for row in conn.execute("PRAGMA table_info(runs)")}
        retention = conn.execute(
            "SELECT retain_history FROM runs WHERE id='existing-run'"
        ).fetchone()[0]
        version = conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()[0]
    assert migrated is not None
    assert "retain_history" in columns
    assert retention == 1
    assert version == str(_SCHEMA_VERSION)


def test_invalid_sqlite_database_fails_closed(tmp_path):
    path = tmp_path / "corrupt.db"
    path.write_bytes(b"this is not a sqlite database")

    with pytest.raises(sqlite3.DatabaseError):
        SessionStore(path)


def test_a_corrupt_version_stamp_does_not_wedge_the_app(tmp_path):
    # A non-numeric stamp is not evidence of a newer schema, so it must not
    # trip the fence and lock the user out of their own transcripts.
    path = tmp_path / "garbled.db"
    SessionStore(path)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "INSERT OR REPLACE INTO schema_meta "
            "(key, value) VALUES ('schema_version', "
            "'v5')"
        )

    SessionStore(path)
    assert _stamped_version(path) == str(_SCHEMA_VERSION)
