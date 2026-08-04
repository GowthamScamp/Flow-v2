"""
Short-term memory: the durable record of sessions and their messages.

SQLite via the stdlib, so this works on a bare machine with nothing installed.
Writes happen on a worker thread (``asyncio.to_thread``) because sqlite3 is
blocking and the loop that calls us is async — a slow disk must never stall the
event loop that's streaming tokens to the browser.

The schema is deliberately close to the wire shape of ``ChatMessage`` so restoring
a session is a straight read, not a migration:

    sessions(id, mode, title, created_at, updated_at)
    messages(id, session_id, seq, role, content, tool_calls, tool_call_id, name, created_at)

``tool_calls`` is stored as a JSON blob: it's a list whose shape is owned by the
event layer, and denormalizing it into its own table would buy nothing here — we
only ever read it back whole, in order, to rebuild a conversation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..agent.events import ChatMessage, ToolCall
from ..file_security import ensure_private_directory, ensure_private_file

_SCHEMA_VERSION = 5

_SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id          TEXT PRIMARY KEY,
    mode        TEXT NOT NULL,
    title       TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    provider_profile_id TEXT,
    provider_snapshot TEXT,
    workspace_profile_id TEXT,
    workspace_snapshot TEXT,
    permission_snapshot TEXT,
    context_summary TEXT,
    requires_rebind INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id   TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    seq          INTEGER NOT NULL,
    role         TEXT NOT NULL,
    content      TEXT,
    tool_calls   TEXT,
    tool_call_id TEXT,
    name         TEXT,
    created_at   REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, seq);
CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at DESC);

CREATE TABLE IF NOT EXISTS runs (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    turn_id         TEXT NOT NULL,
    status          TEXT NOT NULL,
    started_at      REAL NOT NULL,
    completed_at    REAL,
    outcome         TEXT,
    error_code      TEXT,
    usage_json      TEXT,
    snapshot_json   TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_session_started
    ON runs(session_id, started_at DESC);

CREATE TABLE IF NOT EXISTS run_events (
    run_id          TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    sequence        INTEGER NOT NULL,
    event_type      TEXT NOT NULL,
    payload_json    TEXT NOT NULL,
    created_at      REAL NOT NULL,
    PRIMARY KEY(run_id, sequence)
);
CREATE INDEX IF NOT EXISTS idx_run_events_created
    ON run_events(run_id, sequence);

CREATE TABLE IF NOT EXISTS vector_deletions (
    session_id      TEXT PRIMARY KEY,
    created_at      REAL NOT NULL,
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT
);
CREATE INDEX IF NOT EXISTS idx_vector_deletions_created
    ON vector_deletions(created_at);

CREATE TABLE IF NOT EXISTS plans (
    session_id      TEXT PRIMARY KEY REFERENCES sessions(id) ON DELETE CASCADE,
    run_id          TEXT,
    steps_json      TEXT NOT NULL,
    updated_at      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS artifacts (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    run_id          TEXT,
    kind            TEXT NOT NULL,
    title           TEXT NOT NULL,
    content         TEXT NOT NULL,
    metadata_json   TEXT,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_artifacts_session ON artifacts(session_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS approvals (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    run_id          TEXT,
    turn_id         TEXT,
    tool_call_id    TEXT,
    kind            TEXT NOT NULL,
    summary         TEXT NOT NULL,
    decision        TEXT NOT NULL,
    decided_by      TEXT NOT NULL DEFAULT 'local-user',
    created_at      REAL NOT NULL,
    decided_at      REAL
);

CREATE TABLE IF NOT EXISTS research_sources (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    run_id          TEXT,
    url             TEXT NOT NULL,
    title           TEXT NOT NULL DEFAULT '',
    status          TEXT NOT NULL,
    metadata_json   TEXT,
    content_hash    TEXT,
    retrieved_at    REAL,
    error           TEXT,
    UNIQUE(session_id, url)
);
CREATE INDEX IF NOT EXISTS idx_sources_session ON research_sources(session_id, retrieved_at DESC);

CREATE TABLE IF NOT EXISTS research_documents (
    id              TEXT PRIMARY KEY,
    source_id       TEXT NOT NULL REFERENCES research_sources(id) ON DELETE CASCADE,
    media_type      TEXT NOT NULL,
    content         TEXT NOT NULL,
    content_hash    TEXT NOT NULL,
    created_at      REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS research_notes (
    id              TEXT PRIMARY KEY,
    session_id      TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    run_id          TEXT,
    source_id       TEXT NOT NULL REFERENCES research_sources(id) ON DELETE CASCADE,
    question        TEXT NOT NULL,
    excerpt         TEXT NOT NULL,
    note            TEXT NOT NULL,
    created_at      REAL NOT NULL,
    updated_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_session ON research_notes(session_id, question);

CREATE TABLE IF NOT EXISTS citations (
    id              TEXT PRIMARY KEY,
    artifact_id     TEXT NOT NULL REFERENCES artifacts(id) ON DELETE CASCADE,
    source_id       TEXT NOT NULL REFERENCES research_sources(id) ON DELETE CASCADE,
    note_id         TEXT REFERENCES research_notes(id) ON DELETE SET NULL,
    citation_number INTEGER NOT NULL DEFAULT 0,
    locator         TEXT,
    claim_text      TEXT NOT NULL
);
"""


@dataclass
class SessionRow:
    id: str
    mode: str
    title: str
    created_at: float
    updated_at: float
    message_count: int = 0
    provider_profile_id: str | None = None
    provider_snapshot: dict | None = None
    workspace_profile_id: str | None = None
    workspace_snapshot: dict | None = None
    permission_snapshot: dict | None = None
    context_summary: str | None = None
    requires_rebind: bool = False


@dataclass
class RunRow:
    id: str
    session_id: str
    turn_id: str
    status: str
    started_at: float
    completed_at: float | None = None
    outcome: str | None = None
    error_code: str | None = None
    usage: dict | None = None
    snapshot: dict | None = None


@dataclass
class RunEventRow:
    run_id: str
    sequence: int
    event_type: str
    payload: dict[str, Any]
    created_at: float


@dataclass
class ArtifactRow:
    id: str
    session_id: str
    run_id: str | None
    kind: str
    title: str
    content: str
    metadata: dict[str, Any]
    created_at: float
    updated_at: float


@dataclass
class ResearchSourceRow:
    id: str
    session_id: str
    run_id: str | None
    url: str
    title: str
    status: str
    metadata: dict[str, Any]
    content_hash: str | None
    retrieved_at: float | None
    error: str | None


@dataclass
class ResearchDocumentRow:
    id: str
    source_id: str
    media_type: str
    content: str
    content_hash: str
    created_at: float


@dataclass
class ResearchNoteRow:
    id: str
    session_id: str
    run_id: str | None
    source_id: str
    question: str
    excerpt: str
    note: str
    created_at: float
    updated_at: float


@dataclass
class CitationRow:
    id: str
    artifact_id: str
    source_id: str
    note_id: str | None
    citation_number: int
    locator: str | None
    claim_text: str


class SessionStore:
    """Async-friendly wrapper over a SQLite file of sessions and messages."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        ensure_private_directory(self._path.parent)
        ensure_private_file(self._path)
        self._init_schema()

    # -- connection helpers ---------------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        # check_same_thread=False: each call runs on an arbitrary worker thread,
        # and we open/close a fresh connection per operation, so there's no
        # cross-thread sharing of a single connection object.
        conn = sqlite3.connect(self._path, timeout=5.0, check_same_thread=False)
        ensure_private_file(self._path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            # WAL allows transcript reads while a streamed turn is being saved.
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(_SCHEMA)
            self._migrate_legacy_sessions(conn)
            self._migrate_research_citations(conn)
            self._repair_message_sequences(conn)
            conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS ux_messages_session_seq "
                "ON messages(session_id, seq)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('schema_version', ?)",
                (str(_SCHEMA_VERSION),),
            )

    @staticmethod
    def _migrate_legacy_sessions(conn: sqlite3.Connection) -> None:
        """Add snapshot columns to databases created by the prototype.

        SQLite has no ``ADD COLUMN IF NOT EXISTS`` on supported versions, so the
        migration is driven by table metadata and is safe to rerun on every boot.
        """
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)")}
        columns = {
            "provider_profile_id": "TEXT",
            "provider_snapshot": "TEXT",
            "workspace_profile_id": "TEXT",
            "workspace_snapshot": "TEXT",
            "permission_snapshot": "TEXT",
            "context_summary": "TEXT",
            "requires_rebind": "INTEGER NOT NULL DEFAULT 0",
        }
        for name, definition in columns.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} {definition}")

    @staticmethod
    def _migrate_research_citations(conn: sqlite3.Connection) -> None:
        """Add structured numbering to citation rows created by schema v2."""

        existing = {row["name"] for row in conn.execute("PRAGMA table_info(citations)")}
        if "citation_number" not in existing:
            conn.execute(
                "ALTER TABLE citations ADD COLUMN citation_number INTEGER NOT NULL DEFAULT 0"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_citations_artifact "
            "ON citations(artifact_id, citation_number, id)"
        )

    @staticmethod
    def _repair_message_sequences(conn: sqlite3.Connection) -> None:
        """Preserve and re-sequence prototype histories that contain duplicate seqs.

        Early WebSocket tasks could append concurrently. Ordering by the old seq
        and insertion id retains their best available chronology before the new
        uniqueness constraint prevents the race from recurring.
        """
        duplicates = conn.execute(
            "SELECT 1 FROM messages GROUP BY session_id, seq HAVING COUNT(*) > 1 LIMIT 1"
        ).fetchone()
        if duplicates is None:
            return
        session_ids = [
            row["session_id"]
            for row in conn.execute("SELECT DISTINCT session_id FROM messages")
        ]
        for session_id in session_ids:
            rows = conn.execute(
                "SELECT id FROM messages WHERE session_id=? ORDER BY seq, id",
                (session_id,),
            ).fetchall()
            # Shift out of the positive range first to avoid transient collisions.
            conn.execute("UPDATE messages SET seq = -id WHERE session_id=?", (session_id,))
            conn.executemany(
                "UPDATE messages SET seq=? WHERE id=?",
                [(sequence, row["id"]) for sequence, row in enumerate(rows)],
            )

    # -- sync implementations (run on a worker thread) ------------------------

    def _create_session_sync(
        self,
        mode: str,
        title: str,
        provider_profile_id: str | None,
        provider_snapshot: dict | None,
        workspace_profile_id: str | None,
        workspace_snapshot: dict | None,
        permission_snapshot: dict | None,
        requires_rebind: bool,
    ) -> str:
        session_id = uuid.uuid4().hex
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO sessions "
                "(id, mode, title, created_at, updated_at, provider_profile_id, "
                "provider_snapshot, workspace_profile_id, workspace_snapshot, "
                "permission_snapshot, requires_rebind) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    session_id,
                    mode,
                    title,
                    now,
                    now,
                    provider_profile_id,
                    json.dumps(provider_snapshot) if provider_snapshot is not None else None,
                    workspace_profile_id,
                    json.dumps(workspace_snapshot) if workspace_snapshot is not None else None,
                    json.dumps(permission_snapshot) if permission_snapshot is not None else None,
                    int(requires_rebind),
                ),
            )
        return session_id

    @staticmethod
    def _row_values(session_id: str, seq: int, message: ChatMessage, now: float) -> tuple:
        """One message flattened into INSERT parameter order."""
        return (
            session_id,
            seq,
            message.role,
            message.content,
            json.dumps([tc.__dict__ for tc in message.tool_calls]) if message.tool_calls else None,
            message.tool_call_id,
            message.name,
            now,
        )

    def _append_many_sync(self, session_id: str, messages: list[ChatMessage]) -> None:
        """Write a batch of messages in **one** connection and one transaction.

        The naive shape — loop and call a single-message append — cost one
        `sqlite3.connect()`, one `PRAGMA`, one `MAX(seq)` scan, one redundant
        `UPDATE sessions`, and one thread hop *per message*. For a typical
        16-message turn that measured **112 ms**; batched it is **6.1 ms** (18×),
        and 18 connections become 1.
        """
        if not messages:
            return
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT COALESCE(MAX(seq), -1) + 1 AS next FROM messages WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            start = row["next"]
            conn.executemany(
                "INSERT INTO messages "
                "(session_id, seq, role, content, tool_calls, tool_call_id, name, created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                [
                    self._row_values(session_id, start + i, m, now)
                    for i, m in enumerate(messages)
                ],
            )
            conn.execute("UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id))

    def _append_sync(self, session_id: str, message: ChatMessage) -> None:
        self._append_many_sync(session_id, [message])

    def _messages_sync(self, session_id: str) -> list[ChatMessage]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT role, content, tool_calls, tool_call_id, name "
                "FROM messages WHERE session_id = ? ORDER BY seq",
                (session_id,),
            ).fetchall()
        return [
            ChatMessage(
                role=r["role"],
                content=r["content"],
                tool_calls=[ToolCall(**tc) for tc in json.loads(r["tool_calls"])]
                if r["tool_calls"]
                else [],
                tool_call_id=r["tool_call_id"],
                name=r["name"],
            )
            for r in rows
        ]

    # One definition of the session projection, used by both readers below.
    _SESSION_SELECT = (
        "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS n "
        "FROM sessions s"
    )

    @staticmethod
    def _to_session_row(r: sqlite3.Row) -> SessionRow:
        def parsed(column: str) -> dict | None:
            value = r[column]
            if not value:
                return None
            try:
                result = json.loads(value)
                return result if isinstance(result, dict) else None
            except (TypeError, json.JSONDecodeError):
                return None

        return SessionRow(
            id=r["id"],
            mode=r["mode"],
            title=r["title"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
            message_count=r["n"],
            provider_profile_id=r["provider_profile_id"],
            provider_snapshot=parsed("provider_snapshot"),
            workspace_profile_id=r["workspace_profile_id"],
            workspace_snapshot=parsed("workspace_snapshot"),
            permission_snapshot=parsed("permission_snapshot"),
            context_summary=r["context_summary"],
            requires_rebind=bool(r["requires_rebind"]),
        )

    def _sessions_sync(self, limit: int) -> list[SessionRow]:
        with self._connect() as conn:
            rows = conn.execute(
                f"{self._SESSION_SELECT} ORDER BY s.updated_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._to_session_row(r) for r in rows]

    def _set_title_sync(self, session_id: str, title: str) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE sessions SET title = ? WHERE id = ?", (title, session_id))

    def _get_session_sync(self, session_id: str) -> SessionRow | None:
        with self._connect() as conn:
            r = conn.execute(f"{self._SESSION_SELECT} WHERE s.id = ?", (session_id,)).fetchone()
        return None if r is None else self._to_session_row(r)

    def _delete_sync(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO vector_deletions (session_id, created_at) VALUES (?, ?) "
                "ON CONFLICT(session_id) DO NOTHING",
                (session_id, time.time()),
            )
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def _prune_older_than_sync(self, cutoff: float) -> list[str]:
        """Delete sessions whose last activity is older than ``cutoff``.

        Foreign-key cascades remove runs, plans, approvals, artifacts, and
        research provenance in the same transaction. Returned IDs let the
        vector store remove the corresponding semantic memories.
        """

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM sessions WHERE updated_at < ? ORDER BY updated_at",
                (float(cutoff),),
            ).fetchall()
            session_ids = [str(row["id"]) for row in rows]
            if session_ids:
                conn.executemany(
                    "INSERT INTO vector_deletions (session_id, created_at) VALUES (?, ?) "
                    "ON CONFLICT(session_id) DO NOTHING",
                    [(session_id, time.time()) for session_id in session_ids],
                )
                conn.executemany(
                    "DELETE FROM sessions WHERE id = ?",
                    [(session_id,) for session_id in session_ids],
                )
        return session_ids

    def _vector_deletions_sync(self, limit: int) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT session_id FROM vector_deletions ORDER BY created_at LIMIT ?",
                (max(1, min(limit, 1_000)),),
            ).fetchall()
        return [str(row["session_id"]) for row in rows]

    def _complete_vector_deletion_sync(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM vector_deletions WHERE session_id=?", (session_id,))

    def _fail_vector_deletion_sync(self, session_id: str, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE vector_deletions SET attempts=attempts+1, last_error=? "
                "WHERE session_id=?",
                (error[:2_000], session_id),
            )

    def _update_session_sync(self, session_id: str, fields: dict[str, object]) -> bool:
        allowed = {
            "title",
            "provider_profile_id",
            "provider_snapshot",
            "workspace_profile_id",
            "workspace_snapshot",
            "permission_snapshot",
            "context_summary",
            "requires_rebind",
        }
        values: dict[str, object] = {}
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key.endswith("_snapshot") and isinstance(value, dict):
                value = json.dumps(value)
            if key == "requires_rebind":
                value = int(bool(value))
            values[key] = value
        if not values:
            return False
        values["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._connect() as conn:
            cursor = conn.execute(
                f"UPDATE sessions SET {assignments} WHERE id = ?",
                (*values.values(), session_id),
            )
        return cursor.rowcount > 0

    def _create_run_sync(
        self,
        session_id: str,
        run_id: str,
        turn_id: str,
        snapshot: dict | None,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs "
                "(id, session_id, turn_id, status, started_at, snapshot_json) "
                "VALUES (?,?,?,?,?,?)",
                (
                    run_id,
                    session_id,
                    turn_id,
                    "planning",
                    now,
                    json.dumps(snapshot) if snapshot is not None else None,
                ),
            )
            # Starting/resuming a run is session activity even when transcript
            # retention is disabled. Without this touch, lazy retention could
            # prune an old session while its newly started run is still active.
            conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))

    def _finish_run_sync(
        self,
        run_id: str,
        status: str,
        outcome: str | None,
        error_code: str | None,
        usage: dict | None,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE runs SET status=?, completed_at=?, outcome=?, error_code=?, usage_json=? "
                "WHERE id=?",
                (
                    status,
                    time.time(),
                    outcome,
                    error_code,
                    json.dumps(usage) if usage is not None else None,
                    run_id,
                ),
            )

    def _interrupt_incomplete_runs_sync(self) -> int:
        """Reconcile runs that lost their owning process after a crash/restart."""

        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status='failed', completed_at=?, "
                "outcome='interrupted', error_code='backend_restarted' "
                "WHERE completed_at IS NULL AND status IN "
                "('queued','planning','executing','verifying','awaiting_approval')",
                (now,),
            )
        return cursor.rowcount

    def _update_run_status_sync(self, run_id: str, status: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status=? WHERE id=? AND completed_at IS NULL",
                (status, run_id),
            )
        return cursor.rowcount > 0

    @staticmethod
    def _to_run_row(r: sqlite3.Row) -> RunRow:
        def parsed(value: str | None) -> dict | None:
            try:
                result = json.loads(value) if value else None
                return result if isinstance(result, dict) else None
            except json.JSONDecodeError:
                return None

        return RunRow(
            id=r["id"],
            session_id=r["session_id"],
            turn_id=r["turn_id"],
            status=r["status"],
            started_at=r["started_at"],
            completed_at=r["completed_at"],
            outcome=r["outcome"],
            error_code=r["error_code"],
            usage=parsed(r["usage_json"]),
            snapshot=parsed(r["snapshot_json"]),
        )

    def _runs_sync(self, session_id: str, limit: int) -> list[RunRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM runs WHERE session_id=? ORDER BY started_at DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [self._to_run_row(row) for row in rows]

    def _list_runs_sync(self, status: str | None, limit: int) -> list[RunRow]:
        sql = "SELECT * FROM runs"
        params: list[object] = []
        if status:
            sql += " WHERE status=?"
            params.append(status)
        sql += " ORDER BY started_at DESC LIMIT ?"
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        return [self._to_run_row(row) for row in rows]

    def _get_run_sync(self, run_id: str) -> RunRow | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return self._to_run_row(row) if row is not None else None

    def _append_run_event_sync(
        self,
        run_id: str,
        sequence: int,
        event_type: str,
        payload: dict[str, Any],
        created_at: float,
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO run_events "
                "(run_id, sequence, event_type, payload_json, created_at) "
                "VALUES (?,?,?,?,?)",
                (run_id, sequence, event_type, json.dumps(payload), created_at),
            )

    def _run_events_sync(
        self, run_id: str, after_sequence: int, limit: int
    ) -> list[RunEventRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM run_events WHERE run_id=? AND sequence>? "
                "ORDER BY sequence LIMIT ?",
                (run_id, after_sequence, limit),
            ).fetchall()
        events: list[RunEventRow] = []
        for row in rows:
            try:
                payload = json.loads(row["payload_json"])
            except json.JSONDecodeError:
                payload = {}
            events.append(
                RunEventRow(
                    run_id=row["run_id"],
                    sequence=row["sequence"],
                    event_type=row["event_type"],
                    payload=payload if isinstance(payload, dict) else {},
                    created_at=row["created_at"],
                )
            )
        return events

    def _save_plan_sync(
        self, session_id: str, run_id: str | None, steps: list[dict[str, Any]]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO plans (session_id, run_id, steps_json, updated_at) VALUES (?,?,?,?) "
                "ON CONFLICT(session_id) DO UPDATE SET run_id=excluded.run_id, "
                "steps_json=excluded.steps_json, updated_at=excluded.updated_at",
                (session_id, run_id, json.dumps(steps), time.time()),
            )

    def _record_approval_sync(
        self,
        approval_id: str,
        session_id: str,
        run_id: str | None,
        turn_id: str | None,
        tool_call_id: str | None,
        kind: str,
        summary: str,
        decision: str,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO approvals "
                "(id, session_id, run_id, turn_id, tool_call_id, kind, summary, decision, "
                "decided_by, created_at, decided_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    approval_id,
                    session_id,
                    run_id,
                    turn_id,
                    tool_call_id,
                    kind,
                    summary,
                    decision,
                    "local-user",
                    now,
                    now,
                ),
            )

    @staticmethod
    def _to_artifact_row(row: sqlite3.Row) -> ArtifactRow:
        try:
            metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
        except json.JSONDecodeError:
            metadata = {}
        return ArtifactRow(
            id=row["id"],
            session_id=row["session_id"],
            run_id=row["run_id"],
            kind=row["kind"],
            title=row["title"],
            content=row["content"],
            metadata=metadata if isinstance(metadata, dict) else {},
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _upsert_artifact_sync(
        self,
        artifact_id: str,
        session_id: str,
        run_id: str | None,
        kind: str,
        title: str,
        content: str,
        metadata: dict[str, Any] | None,
    ) -> ArtifactRow:
        now = time.time()
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT session_id FROM artifacts WHERE id=?", (artifact_id,)
            ).fetchone()
            if existing is not None and existing["session_id"] != session_id:
                raise ValueError("an artifact ID cannot be moved to another session")
            conn.execute(
                "INSERT INTO artifacts "
                "(id, session_id, run_id, kind, title, content, metadata_json, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "run_id=excluded.run_id, kind=excluded.kind, title=excluded.title, "
                "content=excluded.content, metadata_json=excluded.metadata_json, "
                "updated_at=excluded.updated_at",
                (
                    artifact_id,
                    session_id,
                    run_id,
                    kind,
                    title,
                    content,
                    json.dumps(metadata or {}),
                    now,
                    now,
                ),
            )
            conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
            row = conn.execute("SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
        assert row is not None
        return self._to_artifact_row(row)

    def _artifact_sync(self, artifact_id: str) -> ArtifactRow | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
        return None if row is None else self._to_artifact_row(row)

    def _artifacts_sync(self, session_id: str, limit: int) -> list[ArtifactRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM artifacts WHERE session_id=? ORDER BY updated_at DESC LIMIT ?",
                (session_id, limit),
            ).fetchall()
        return [self._to_artifact_row(row) for row in rows]

    @staticmethod
    def _to_research_source_row(row: sqlite3.Row) -> ResearchSourceRow:
        try:
            metadata = json.loads(row["metadata_json"]) if row["metadata_json"] else {}
        except (json.JSONDecodeError, TypeError):
            metadata = {}
        return ResearchSourceRow(
            id=row["id"],
            session_id=row["session_id"],
            run_id=row["run_id"],
            url=row["url"],
            title=row["title"],
            status=row["status"],
            metadata=metadata if isinstance(metadata, dict) else {},
            content_hash=row["content_hash"],
            retrieved_at=row["retrieved_at"],
            error=row["error"],
        )

    def _upsert_research_source_sync(
        self,
        source_id: str,
        session_id: str,
        run_id: str | None,
        url: str,
        title: str,
        status: str,
        metadata: dict[str, Any] | None,
        content_hash: str | None,
        retrieved_at: float | None,
        error: str | None,
    ) -> ResearchSourceRow:
        if not source_id or not session_id or not url or not status:
            raise ValueError("source_id, session_id, url, and status are required")
        with self._connect() as conn:
            by_id = conn.execute(
                "SELECT id, session_id, url FROM research_sources WHERE id=?", (source_id,)
            ).fetchone()
            if by_id is not None and (
                by_id["session_id"] != session_id or by_id["url"] != url
            ):
                raise ValueError("a research source ID cannot be moved to another session or URL")
            by_url = conn.execute(
                "SELECT id FROM research_sources WHERE session_id=? AND url=?",
                (session_id, url),
            ).fetchone()
            # URL is the natural identity within a session. Reuse the existing
            # ID so refreshing a source cannot orphan its documents and notes.
            effective_id = by_url["id"] if by_url is not None else source_id
            conn.execute(
                "INSERT INTO research_sources "
                "(id, session_id, run_id, url, title, status, metadata_json, content_hash, "
                "retrieved_at, error) VALUES (?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET run_id=excluded.run_id, title=excluded.title, "
                "status=excluded.status, metadata_json=excluded.metadata_json, "
                "content_hash=excluded.content_hash, retrieved_at=excluded.retrieved_at, "
                "error=excluded.error",
                (
                    effective_id,
                    session_id,
                    run_id,
                    url,
                    title,
                    status,
                    json.dumps(metadata or {}, separators=(",", ":"), sort_keys=True),
                    content_hash,
                    retrieved_at,
                    error,
                ),
            )
            row = conn.execute(
                "SELECT * FROM research_sources WHERE id=?", (effective_id,)
            ).fetchone()
        assert row is not None
        return self._to_research_source_row(row)

    def _research_source_sync(self, source_id: str) -> ResearchSourceRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_sources WHERE id=?", (source_id,)
            ).fetchone()
        return None if row is None else self._to_research_source_row(row)

    def _research_sources_sync(self, session_id: str, limit: int) -> list[ResearchSourceRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_sources WHERE session_id=? "
                "ORDER BY COALESCE(retrieved_at, 0) DESC, id ASC LIMIT ?",
                (session_id, max(1, min(limit, 1_000))),
            ).fetchall()
        return [self._to_research_source_row(row) for row in rows]

    def _delete_research_source_sync(self, source_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM research_sources WHERE id=?", (source_id,))
        return cursor.rowcount > 0

    @staticmethod
    def _to_research_document_row(row: sqlite3.Row) -> ResearchDocumentRow:
        return ResearchDocumentRow(
            id=row["id"],
            source_id=row["source_id"],
            media_type=row["media_type"],
            content=row["content"],
            content_hash=row["content_hash"],
            created_at=row["created_at"],
        )

    def _upsert_research_document_sync(
        self,
        document_id: str,
        source_id: str,
        media_type: str,
        content: str,
        content_hash: str | None,
    ) -> ResearchDocumentRow:
        if not document_id or not source_id or not media_type:
            raise ValueError("document_id, source_id, and media_type are required")
        actual_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if content_hash is not None and content_hash != actual_hash:
            raise ValueError("research document content hash does not match its content")
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT source_id FROM research_documents WHERE id=?", (document_id,)
            ).fetchone()
            if existing is not None and existing["source_id"] != source_id:
                raise ValueError("a research document ID cannot be moved to another source")
            conn.execute(
                "INSERT INTO research_documents "
                "(id, source_id, media_type, content, content_hash, created_at) "
                "VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "media_type=excluded.media_type, content=excluded.content, "
                "content_hash=excluded.content_hash",
                (document_id, source_id, media_type, content, actual_hash, time.time()),
            )
            row = conn.execute(
                "SELECT * FROM research_documents WHERE id=?", (document_id,)
            ).fetchone()
        assert row is not None
        return self._to_research_document_row(row)

    def _research_document_sync(self, document_id: str) -> ResearchDocumentRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_documents WHERE id=?", (document_id,)
            ).fetchone()
        return None if row is None else self._to_research_document_row(row)

    def _research_documents_sync(
        self, source_id: str, limit: int
    ) -> list[ResearchDocumentRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_documents WHERE source_id=? "
                "ORDER BY created_at DESC, id ASC LIMIT ?",
                (source_id, max(1, min(limit, 1_000))),
            ).fetchall()
        return [self._to_research_document_row(row) for row in rows]

    def _delete_research_document_sync(self, document_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM research_documents WHERE id=?", (document_id,))
        return cursor.rowcount > 0

    @staticmethod
    def _to_research_note_row(row: sqlite3.Row) -> ResearchNoteRow:
        return ResearchNoteRow(
            id=row["id"],
            session_id=row["session_id"],
            run_id=row["run_id"],
            source_id=row["source_id"],
            question=row["question"],
            excerpt=row["excerpt"],
            note=row["note"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _upsert_research_note_sync(
        self,
        note_id: str,
        session_id: str,
        run_id: str | None,
        source_id: str,
        question: str,
        excerpt: str,
        note: str,
    ) -> ResearchNoteRow:
        if not note_id or not session_id or not source_id or not excerpt or not note:
            raise ValueError("note_id, session_id, source_id, excerpt, and note are required")
        now = time.time()
        with self._connect() as conn:
            source = conn.execute(
                "SELECT session_id FROM research_sources WHERE id=?", (source_id,)
            ).fetchone()
            if source is None:
                raise ValueError("research note source does not exist")
            if source["session_id"] != session_id:
                raise ValueError("research notes must belong to the same session as their source")
            existing = conn.execute(
                "SELECT session_id, source_id FROM research_notes WHERE id=?", (note_id,)
            ).fetchone()
            if existing is not None and (
                existing["session_id"] != session_id or existing["source_id"] != source_id
            ):
                raise ValueError("a research note ID cannot be moved to another session or source")
            conn.execute(
                "INSERT INTO research_notes "
                "(id, session_id, run_id, source_id, question, excerpt, note, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "run_id=excluded.run_id, question=excluded.question, excerpt=excluded.excerpt, "
                "note=excluded.note, updated_at=excluded.updated_at",
                (note_id, session_id, run_id, source_id, question, excerpt, note, now, now),
            )
            row = conn.execute("SELECT * FROM research_notes WHERE id=?", (note_id,)).fetchone()
        assert row is not None
        return self._to_research_note_row(row)

    def _research_note_sync(self, note_id: str) -> ResearchNoteRow | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM research_notes WHERE id=?", (note_id,)).fetchone()
        return None if row is None else self._to_research_note_row(row)

    def _research_notes_sync(
        self, session_id: str, limit: int, question: str | None
    ) -> list[ResearchNoteRow]:
        sql = "SELECT * FROM research_notes WHERE session_id=?"
        parameters: list[Any] = [session_id]
        if question is not None:
            sql += " AND question=?"
            parameters.append(question)
        sql += " ORDER BY updated_at DESC, id ASC LIMIT ?"
        parameters.append(max(1, min(limit, 1_000)))
        with self._connect() as conn:
            rows = conn.execute(sql, parameters).fetchall()
        return [self._to_research_note_row(row) for row in rows]

    def _delete_research_note_sync(self, note_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM research_notes WHERE id=?", (note_id,))
        return cursor.rowcount > 0

    @staticmethod
    def _to_citation_row(row: sqlite3.Row) -> CitationRow:
        return CitationRow(
            id=row["id"],
            artifact_id=row["artifact_id"],
            source_id=row["source_id"],
            note_id=row["note_id"],
            citation_number=int(row["citation_number"]),
            locator=row["locator"],
            claim_text=row["claim_text"],
        )

    def _replace_citations_sync(
        self, artifact_id: str, citations: list[dict[str, Any]]
    ) -> list[CitationRow]:
        """Replace one report's provenance map in a validated transaction."""

        with self._connect() as conn:
            artifact = conn.execute(
                "SELECT session_id FROM artifacts WHERE id=?", (artifact_id,)
            ).fetchone()
            if artifact is None:
                raise ValueError("citation artifact does not exist")
            session_id = artifact["session_id"]
            validated: list[tuple[str, str, str | None, int, str | None, str]] = []
            for value in citations:
                citation_id = str(value.get("id") or uuid.uuid4().hex)
                source_id = str(value.get("source_id") or "")
                note_id_value = value.get("note_id")
                note_id = str(note_id_value) if note_id_value else None
                number_value = value.get("citation_number")
                if isinstance(number_value, bool) or not isinstance(number_value, int):
                    raise ValueError("citation_number must be a positive integer")
                citation_number = number_value
                locator_value = value.get("locator")
                locator = str(locator_value)[:500] if locator_value is not None else None
                claim_text = str(value.get("claim_text") or "").strip()[:4_000]
                if not citation_id or not source_id or citation_number < 1 or not claim_text:
                    raise ValueError(
                        "citation id, source, positive number, and claim text are required"
                    )
                source = conn.execute(
                    "SELECT session_id FROM research_sources WHERE id=?", (source_id,)
                ).fetchone()
                if source is None or source["session_id"] != session_id:
                    raise ValueError(
                        "citations must reference a source in the report's session"
                    )
                if note_id is not None:
                    note = conn.execute(
                        "SELECT source_id FROM research_notes WHERE id=?", (note_id,)
                    ).fetchone()
                    if note is None or note["source_id"] != source_id:
                        raise ValueError(
                            "citation notes must exist and reference the same source"
                        )
                validated.append(
                    (
                        citation_id,
                        source_id,
                        note_id,
                        citation_number,
                        locator,
                        claim_text,
                    )
                )

            conn.execute("DELETE FROM citations WHERE artifact_id=?", (artifact_id,))
            conn.executemany(
                "INSERT INTO citations "
                "(id, artifact_id, source_id, note_id, citation_number, locator, claim_text) "
                "VALUES (?,?,?,?,?,?,?)",
                [
                    (citation_id, artifact_id, source_id, note_id, number, locator, claim)
                    for citation_id, source_id, note_id, number, locator, claim in validated
                ],
            )
            rows = conn.execute(
                "SELECT * FROM citations WHERE artifact_id=? "
                "ORDER BY citation_number, id",
                (artifact_id,),
            ).fetchall()
        return [self._to_citation_row(row) for row in rows]

    def _citations_sync(self, artifact_id: str) -> list[CitationRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM citations WHERE artifact_id=? "
                "ORDER BY citation_number, id",
                (artifact_id,),
            ).fetchall()
        return [self._to_citation_row(row) for row in rows]

    def _delete_artifact_sync(self, artifact_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM artifacts WHERE id=?", (artifact_id,))
        return cursor.rowcount > 0

    # -- async API ------------------------------------------------------------

    async def create_session(
        self,
        mode: str,
        title: str = "",
        *,
        provider_profile_id: str | None = None,
        provider_snapshot: dict | None = None,
        workspace_profile_id: str | None = None,
        workspace_snapshot: dict | None = None,
        permission_snapshot: dict | None = None,
        requires_rebind: bool = False,
    ) -> str:
        return await asyncio.to_thread(
            self._create_session_sync,
            mode,
            title,
            provider_profile_id,
            provider_snapshot,
            workspace_profile_id,
            workspace_snapshot,
            permission_snapshot,
            requires_rebind,
        )

    async def append(self, session_id: str, message: ChatMessage) -> None:
        await asyncio.to_thread(self._append_sync, session_id, message)

    async def append_many(self, session_id: str, messages: list[ChatMessage]) -> None:
        """Persist a batch — one connection, one transaction, one thread hop."""
        await asyncio.to_thread(self._append_many_sync, session_id, list(messages))

    async def messages(self, session_id: str) -> list[ChatMessage]:
        return await asyncio.to_thread(self._messages_sync, session_id)

    async def sessions(self, limit: int = 50) -> list[SessionRow]:
        return await asyncio.to_thread(self._sessions_sync, limit)

    async def get_session(self, session_id: str) -> SessionRow | None:
        return await asyncio.to_thread(self._get_session_sync, session_id)

    async def set_title(self, session_id: str, title: str) -> None:
        await asyncio.to_thread(self._set_title_sync, session_id, title)

    async def delete(self, session_id: str) -> None:
        await asyncio.to_thread(self._delete_sync, session_id)

    async def prune_older_than(self, cutoff: float) -> list[str]:
        return await asyncio.to_thread(self._prune_older_than_sync, cutoff)

    async def vector_deletions(self, limit: int = 100) -> list[str]:
        return await asyncio.to_thread(self._vector_deletions_sync, limit)

    async def complete_vector_deletion(self, session_id: str) -> None:
        await asyncio.to_thread(self._complete_vector_deletion_sync, session_id)

    async def fail_vector_deletion(self, session_id: str, error: str) -> None:
        await asyncio.to_thread(self._fail_vector_deletion_sync, session_id, error)

    async def update_session(self, session_id: str, **fields: object) -> bool:
        return await asyncio.to_thread(self._update_session_sync, session_id, fields)

    async def create_run(
        self,
        session_id: str,
        run_id: str,
        turn_id: str,
        snapshot: dict | None = None,
    ) -> None:
        await asyncio.to_thread(self._create_run_sync, session_id, run_id, turn_id, snapshot)

    async def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        outcome: str | None = None,
        error_code: str | None = None,
        usage: dict | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._finish_run_sync,
            run_id,
            status,
            outcome,
            error_code,
            usage,
        )

    async def interrupt_incomplete_runs(self) -> int:
        return await asyncio.to_thread(self._interrupt_incomplete_runs_sync)

    async def runs(self, session_id: str, limit: int = 100) -> list[RunRow]:
        return await asyncio.to_thread(self._runs_sync, session_id, limit)

    async def list_runs(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[RunRow]:
        return await asyncio.to_thread(self._list_runs_sync, status, limit)

    async def get_run(self, run_id: str) -> RunRow | None:
        return await asyncio.to_thread(self._get_run_sync, run_id)

    async def update_run_status(self, run_id: str, status: str) -> bool:
        return await asyncio.to_thread(self._update_run_status_sync, run_id, status)

    async def append_run_event(
        self,
        run_id: str,
        sequence: int,
        event_type: str,
        payload: dict[str, Any],
        created_at: float,
    ) -> None:
        await asyncio.to_thread(
            self._append_run_event_sync,
            run_id,
            sequence,
            event_type,
            payload,
            created_at,
        )

    async def run_events(
        self, run_id: str, *, after_sequence: int = -1, limit: int = 1_000
    ) -> list[RunEventRow]:
        return await asyncio.to_thread(
            self._run_events_sync, run_id, after_sequence, limit
        )

    async def save_plan(
        self, session_id: str, run_id: str | None, steps: list[dict[str, Any]]
    ) -> None:
        await asyncio.to_thread(self._save_plan_sync, session_id, run_id, steps)

    async def record_approval(
        self,
        approval_id: str,
        session_id: str,
        *,
        run_id: str | None,
        turn_id: str | None,
        tool_call_id: str | None,
        kind: str,
        summary: str,
        decision: str,
    ) -> None:
        await asyncio.to_thread(
            self._record_approval_sync,
            approval_id,
            session_id,
            run_id,
            turn_id,
            tool_call_id,
            kind,
            summary,
            decision,
        )

    async def upsert_artifact(
        self,
        artifact_id: str,
        session_id: str,
        *,
        run_id: str | None,
        kind: str,
        title: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> ArtifactRow:
        return await asyncio.to_thread(
            self._upsert_artifact_sync,
            artifact_id,
            session_id,
            run_id,
            kind,
            title,
            content,
            metadata,
        )

    async def artifact(self, artifact_id: str) -> ArtifactRow | None:
        return await asyncio.to_thread(self._artifact_sync, artifact_id)

    async def artifacts(self, session_id: str, limit: int = 100) -> list[ArtifactRow]:
        return await asyncio.to_thread(self._artifacts_sync, session_id, limit)

    async def upsert_research_source(
        self,
        source_id: str,
        session_id: str,
        *,
        run_id: str | None = None,
        url: str,
        title: str = "",
        status: str,
        metadata: dict[str, Any] | None = None,
        content_hash: str | None = None,
        retrieved_at: float | None = None,
        error: str | None = None,
    ) -> ResearchSourceRow:
        return await asyncio.to_thread(
            self._upsert_research_source_sync,
            source_id,
            session_id,
            run_id,
            url,
            title,
            status,
            metadata,
            content_hash,
            retrieved_at,
            error,
        )

    async def research_source(self, source_id: str) -> ResearchSourceRow | None:
        return await asyncio.to_thread(self._research_source_sync, source_id)

    async def research_sources(
        self, session_id: str, limit: int = 100
    ) -> list[ResearchSourceRow]:
        return await asyncio.to_thread(self._research_sources_sync, session_id, limit)

    async def delete_research_source(self, source_id: str) -> bool:
        return await asyncio.to_thread(self._delete_research_source_sync, source_id)

    async def upsert_research_document(
        self,
        document_id: str,
        source_id: str,
        *,
        media_type: str,
        content: str,
        content_hash: str | None = None,
    ) -> ResearchDocumentRow:
        return await asyncio.to_thread(
            self._upsert_research_document_sync,
            document_id,
            source_id,
            media_type,
            content,
            content_hash,
        )

    async def research_document(self, document_id: str) -> ResearchDocumentRow | None:
        return await asyncio.to_thread(self._research_document_sync, document_id)

    async def research_documents(
        self, source_id: str, limit: int = 100
    ) -> list[ResearchDocumentRow]:
        return await asyncio.to_thread(self._research_documents_sync, source_id, limit)

    async def delete_research_document(self, document_id: str) -> bool:
        return await asyncio.to_thread(self._delete_research_document_sync, document_id)

    async def upsert_research_note(
        self,
        note_id: str,
        session_id: str,
        *,
        source_id: str,
        excerpt: str,
        note: str,
        run_id: str | None = None,
        question: str = "",
    ) -> ResearchNoteRow:
        return await asyncio.to_thread(
            self._upsert_research_note_sync,
            note_id,
            session_id,
            run_id,
            source_id,
            question,
            excerpt,
            note,
        )

    async def research_note(self, note_id: str) -> ResearchNoteRow | None:
        return await asyncio.to_thread(self._research_note_sync, note_id)

    async def research_notes(
        self,
        session_id: str,
        limit: int = 100,
        *,
        question: str | None = None,
    ) -> list[ResearchNoteRow]:
        return await asyncio.to_thread(self._research_notes_sync, session_id, limit, question)

    async def delete_research_note(self, note_id: str) -> bool:
        return await asyncio.to_thread(self._delete_research_note_sync, note_id)

    async def replace_citations(
        self, artifact_id: str, citations: list[dict[str, Any]]
    ) -> list[CitationRow]:
        return await asyncio.to_thread(
            self._replace_citations_sync, artifact_id, citations
        )

    async def citations(self, artifact_id: str) -> list[CitationRow]:
        return await asyncio.to_thread(self._citations_sync, artifact_id)

    async def delete_artifact(self, artifact_id: str) -> bool:
        return await asyncio.to_thread(self._delete_artifact_sync, artifact_id)
