from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
from contextlib import closing
from pathlib import Path

import pytest

from app.agent.events import ChatMessage
from app.audit import AuditLog
from app.memory.db import SessionStore


@pytest.mark.asyncio
async def test_session_prune_is_strict_and_cascades_dependents(tmp_path):
    path = tmp_path / "memory.db"
    store = SessionStore(path)
    old = await store.create_session("research", "old")
    boundary = await store.create_session("coding", "boundary")
    fresh = await store.create_session("coding", "fresh")
    await store.append(old, ChatMessage(role="user", content="old message"))
    await store.create_run(old, "old-run", "old-turn", {})
    await store.save_plan(old, "old-run", [{"text": "old", "status": "done"}])
    await store.record_approval(
        "old-approval",
        old,
        run_id="old-run",
        turn_id="old-turn",
        tool_call_id="old-call",
        kind="write",
        summary="old change",
        decision="approved",
    )
    await store.upsert_artifact(
        "old-artifact", old, run_id="old-run", kind="report", title="Old", content="old"
    )
    source = await store.upsert_research_source(
        "old-source",
        old,
        run_id="old-run",
        url="https://example.com/old",
        status="fetched",
    )
    await store.upsert_research_document(
        "old-document", source.id, media_type="text/plain", content="old evidence"
    )
    await store.upsert_research_note(
        "old-note",
        old,
        source_id=source.id,
        run_id="old-run",
        excerpt="old evidence",
        note="old note",
    )

    cutoff = 1_000.0
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "UPDATE sessions SET updated_at=? WHERE id=?", (cutoff - 10, old)
        )
        connection.execute(
            "UPDATE sessions SET updated_at=? WHERE id=?", (cutoff, boundary)
        )
        connection.execute(
            "UPDATE sessions SET updated_at=? WHERE id=?", (cutoff + 10, fresh)
        )

    assert await store.prune_older_than(cutoff) == [old]
    assert await store.get_session(old) is None
    assert await store.messages(old) == []
    assert await store.runs(old) == []
    assert await store.artifacts(old) == []
    assert await store.research_source(source.id) is None
    assert await store.research_document("old-document") is None
    assert await store.research_note("old-note") is None
    assert await store.get_session(boundary) is not None
    assert await store.get_session(fresh) is not None
    with closing(sqlite3.connect(path)) as connection, connection:
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM plans WHERE session_id=?", (old,)
            ).fetchone()[0]
            == 0
        )
        assert (
            connection.execute(
                "SELECT COUNT(*) FROM approvals WHERE session_id=?", (old,)
            ).fetchone()[0]
            == 0
        )


@pytest.mark.asyncio
async def test_audit_prune_compacts_rotations_keeps_boundary_and_can_append(tmp_path):
    path = tmp_path / "audit.log"
    cutoff = 1_000.0
    path.with_name("audit.log.2").write_text(
        json.dumps({"ts": cutoff - 1, "event": "old", "api_key": "sk-old-secret"})
        + "\n",
        encoding="utf-8",
    )
    path.with_name("audit.log.1").write_text(
        json.dumps({"ts": cutoff, "event": "boundary"}) + "\n",
        encoding="utf-8",
    )
    path.write_text(
        json.dumps({"ts": cutoff + 1, "event": "new"}) + "\n", encoding="utf-8"
    )
    log = AuditLog(path, backups=2)

    assert await log.prune_older_than(cutoff) == {"kept": 2, "removed": 1}
    assert [entry["event"] for entry in log.tail()] == ["boundary", "new"]
    assert not path.with_name("audit.log.1").exists()
    assert not path.with_name("audit.log.2").exists()
    assert "sk-old-secret" not in path.read_text(encoding="utf-8")

    await log.record("after")
    assert [entry["event"] for entry in log.tail()] == ["boundary", "new", "after"]
    log.close()


@pytest.mark.asyncio
async def test_a_pinned_task_outlives_the_history_limit(tmp_path: Path) -> None:
    """Pinned to be kept, then deleted after 90 quiet days with everything else."""

    path = tmp_path / "pinned.db"
    store = SessionStore(path)
    pinned = await store.create_session("work", "keep this one")
    plain = await store.create_session("work", "not this one")
    assert await store.update_session(pinned, pinned_at=5.0)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE sessions SET updated_at=10")

    assert await store.prune_older_than(1_000.0) == [plain]
    assert await store.get_session(pinned) is not None

    assert await store.update_session(pinned, pinned_at=None)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE sessions SET updated_at=10")
    assert await store.prune_older_than(1_000.0) == [pinned]


@pytest.mark.asyncio
async def test_one_damaged_character_does_not_end_clean_up_or_export(tmp_path: Path):
    """Left by a power cut in the middle of an accented letter."""

    path = tmp_path / "audit.log"
    path.write_bytes(
        b'{"ts": 1, "event": "old"}\n{"ts": 2000, "event": "caf\xc3\n'
        b'{"ts": 2001, "event": "kept"}\n'
    )
    log = AuditLog(path)

    assert [json.loads(line)["event"] for line in log.iter_jsonl()] == ["old", "kept"]
    assert await log.prune_older_than(1_000.0) == {"kept": 1, "removed": 1}
    assert [entry["event"] for entry in log.tail()] == ["kept"]


@pytest.mark.asyncio
async def test_the_audit_log_is_only_rewritten_when_something_is_old(tmp_path: Path):
    path = tmp_path / "audit.log"
    # A clock put right later leaves a record out of order.
    path.write_text('{"ts": 9000, "event": "a"}\n{"ts": 3000, "event": "b"}\n')
    before = path.stat()
    log = AuditLog(path)

    assert await log.prune_older_than(1_000.0) == {"kept": 0, "removed": 0}
    assert path.stat().st_ino == before.st_ino
    assert path.stat().st_mtime_ns == before.st_mtime_ns

    assert await log.prune_older_than(4_000.0) == {"kept": 1, "removed": 1}


@pytest.mark.asyncio
async def test_flow_closing_during_audit_clean_up_loses_no_record(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "audit.log"
    path.write_text("".join(f'{{"ts": {ts}, "event": "e{ts}"}}\n' for ts in range(3)))
    log = AuditLog(path)
    reached, go_on = threading.Event(), threading.Event()
    read = log._iter_records

    def slow_read():
        for record in read():
            yield record
            reached.set()
            go_on.wait(5)

    monkeypatch.setattr(log, "_iter_records", slow_read)
    pruning = asyncio.create_task(log.prune_older_than(1.0))
    await asyncio.to_thread(reached.wait, 5)
    pruning.cancel()
    await asyncio.gather(pruning, return_exceptions=True)
    last_words = asyncio.create_task(log.record("turn_end"))
    await asyncio.sleep(0.05)
    go_on.set()
    await last_words
    monkeypatch.undo()

    assert log.dropped == 0
    assert [entry["event"] for entry in log.tail()] == ["e0", "e1", "e2", "turn_end"]
    assert os.listdir(tmp_path) == ["audit.log"]


@pytest.fixture
def launch(tmp_path, monkeypatch):
    """Flow's data in a folder of its own, as at a launch."""

    import app.config as config_module
    from app import api_v1
    from app.audit import reset_audit_log
    from app.services import reset_services

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    monkeypatch.setattr(api_v1, "_last_retention_maintenance", None)
    monkeypatch.setattr(api_v1, "_maintenance", None)
    reset_services()
    reset_audit_log()
    yield api_v1
    reset_audit_log()
    reset_services()


@pytest.mark.asyncio
async def test_the_window_has_its_answer_before_the_audit_log_is_pruned(
    launch, monkeypatch
):
    begun, let_go = asyncio.Event(), asyncio.Event()
    pruned: list[str] = []

    async def blocked(self: AuditLog, _cutoff: float) -> dict[str, int]:
        pruned.append("begun")
        begun.set()
        await let_go.wait()
        pruned.append("done")
        return {"kept": 0, "removed": 0}

    monkeypatch.setattr(AuditLog, "prune_older_than", blocked)

    first = await asyncio.wait_for(launch.bootstrap(), 20)
    assert first["api_version"] == "v1"
    await asyncio.wait_for(begun.wait(), 10)
    # A window that asks again meanwhile starts no second one.
    await asyncio.wait_for(launch.bootstrap(), 20)
    assert pruned == ["begun"]
    assert launch._last_retention_maintenance is None

    let_go.set()
    await launch._maintenance
    assert pruned == ["begun", "done"]
    assert launch._last_retention_maintenance is not None


@pytest.mark.asyncio
async def test_closing_flow_does_not_wait_for_the_clean_up(launch, monkeypatch):
    async def endless(self: AuditLog, _cutoff: float) -> dict[str, int]:
        await asyncio.Event().wait()
        raise AssertionError

    monkeypatch.setattr(AuditLog, "prune_older_than", endless)
    await launch.bootstrap()

    await asyncio.wait_for(launch.stop_maintenance(), 5)

    # Not done, so the next launch does it.
    assert launch._last_retention_maintenance is None


@pytest.mark.asyncio
async def test_a_long_history_goes_in_batches_that_let_others_write(
    launch, monkeypatch
):
    store = launch._store()
    old = [await store.create_session("chat", f"old {index}") for index in range(250)]
    recent = await store.create_session("chat", "recent")
    with closing(sqlite3.connect(store._path)) as connection, connection:
        connection.execute("UPDATE sessions SET updated_at=10 WHERE id != ?", (recent,))
    batches: list[int] = []
    prune = SessionStore.prune_older_than

    async def counted(self: SessionStore, cutoff: float, *, limit: int = 100):
        removed = await prune(self, cutoff, limit=limit)
        batches.append(len(removed))
        if len(batches) == 1:
            # The user goes back to one of the rest between two batches.
            back = await store.sessions(limit=300)
            returned.append(next(row.id for row in back if row.id != recent))
            await store.create_run(returned[0], "run-back", "turn-back", {})
        return removed

    returned: list[str] = []
    monkeypatch.setattr(SessionStore, "prune_older_than", counted)
    await launch.bootstrap()
    await launch._maintenance

    assert batches == [100, 100, 49, 0]
    left = {row.id for row in await store.sessions(limit=300)}
    assert left == {recent, *returned}
    assert set(old) - left == set(await store.vector_deletions(limit=1_000))


@pytest.mark.asyncio
async def test_memories_of_a_task_past_its_undo_window_go_at_once(launch, monkeypatch):
    from app.memory import vector

    forgotten: list[str] = []

    class _Vectors:
        async def delete_session(self, session_id: str) -> None:
            forgotten.append(session_id)

    monkeypatch.setattr(vector, "build_vector_store", lambda **_kw: _Vectors())
    service = launch.get_settings_service()
    settings = service.get_settings()
    settings.memory.enabled = True
    service.save_settings(settings)
    store = launch._store()
    past = await store.create_session("chat", "deleted yesterday")
    now = await store.create_session("chat", "deleted now")
    await store.soft_delete(past)
    with closing(sqlite3.connect(store._path)) as connection, connection:
        connection.execute("UPDATE sessions SET deleted_at=10 WHERE id=?", (past,))

    await launch.delete_session(now, undoable=True)
    await launch._maintenance

    assert forgotten == [past]
    assert await store.vector_deletions() == []
