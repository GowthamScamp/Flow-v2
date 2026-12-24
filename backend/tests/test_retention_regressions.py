from __future__ import annotations

import json
import sqlite3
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
