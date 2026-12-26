"""
Short-term memory: the durable record of sessions and their messages.

SQLite via the stdlib, so this works on a bare machine with nothing installed.
Writes happen on a worker thread (``asyncio.to_thread``) because sqlite3 is
blocking and the loop that calls us is async — a slow disk must never stall the
event loop that's streaming tokens to the browser.

The schema is deliberately close to the wire shape of ``ChatMessage`` so restoring
a session is a straight read, not a migration:

    sessions(id, mode, title, created_at, updated_at)
    messages(id, session_id, seq, role, content, tool_calls,
             tool_call_id, name, created_at)

``tool_calls`` is stored as a JSON blob: it's a list whose shape is owned by the
event layer, and denormalizing it into its own table would buy nothing here — we
only ever read it back whole, in order, to rebuild a conversation.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import sqlite3
import threading
import time
import uuid
import weakref
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from ..agent.content import TextPart, content_text, parts_json
from ..agent.events import ChatMessage
from ..file_security import ensure_private_directory, ensure_private_file
from ..migrations import backup_before_upgrade, execute_statements
from ..text_safety import well_formed
from ..usage import (
    ModelCallRecord,
    UsagePeriod,
    UsageReport,
    UsageSummary,
    summarize_usage,
    usage_totals,
)
from . import catalog, recovery, tree

_log = logging.getLogger(__name__)

_SCHEMA_VERSION = 15
#: Full-text search over the pages research has read (migration 15).
_RESEARCH_LIBRARY_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS research_documents_fts USING fts5(
    content, tokenize = 'unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS research_documents_fts_insert
AFTER INSERT ON research_documents BEGIN
    INSERT INTO research_documents_fts(rowid, content)
    VALUES (new.rowid, new.content);
END;
CREATE TRIGGER IF NOT EXISTS research_documents_fts_update
AFTER UPDATE OF content ON research_documents BEGIN
    DELETE FROM research_documents_fts WHERE rowid = old.rowid;
    INSERT INTO research_documents_fts(rowid, content)
    VALUES (new.rowid, new.content);
END;
CREATE TRIGGER IF NOT EXISTS research_documents_fts_delete
AFTER DELETE ON research_documents BEGIN
    DELETE FROM research_documents_fts WHERE rowid = old.rowid;
END;
"""
_T = TypeVar("_T")

#: How long a deleted conversation can be restored before it is purged.
SOFT_DELETE_GRACE_SECONDS = 15 * 60

#: How many events of a deleted task one transaction removes. Their number has no
#: limit, one for each piece of text a run streams, and they take most of the time.
_PRUNE_EVENTS = 10_000
#: How long one call goes on deleting old tasks, once it has done one.
_PRUNE_CALL_S = 1.0


class SessionStoreError(RuntimeError):
    """The transcript database cannot be used as it stands."""


_SCHEMA = (
    "\n"
    "CREATE TABLE IF NOT EXISTS schema_meta (\n"
    "    key         TEXT PRIMARY KEY,\n"
    "    value       TEXT NOT NULL\n"
    ");\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS sessions (\n"
    "    id          TEXT PRIMARY KEY,\n"
    "    mode        TEXT NOT NULL,\n"
    "    title       TEXT NOT NULL DEFAULT '',\n"
    "    created_at  REAL NOT NULL,\n"
    "    updated_at  REAL NOT NULL,\n"
    "    provider_profile_id TEXT,\n"
    "    provider_snapshot TEXT,\n"
    "    workspace_profile_id TEXT,\n"
    "    workspace_snapshot TEXT,\n"
    "    permission_snapshot TEXT,\n"
    "    context_summary TEXT,\n"
    "    requires_rebind INTEGER NOT NULL DEFAULT 0\n"
    ");\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS messages (\n"
    "    id           INTEGER PRIMARY KEY AUTOINCREMENT,\n"
    "    session_id   TEXT NOT NULL REFERENCES sessions(id) "
    "ON DELETE CASCADE,\n"
    "    seq          INTEGER NOT NULL,\n"
    "    role         TEXT NOT NULL,\n"
    "    content      TEXT,\n"
    "    tool_calls   TEXT,\n"
    "    tool_call_id TEXT,\n"
    "    name         TEXT,\n"
    "    created_at   REAL NOT NULL\n"
    ");\n"
    "\n"
    "CREATE INDEX IF NOT EXISTS idx_messages_session ON "
    "messages(session_id, seq);\n"
    "CREATE INDEX IF NOT EXISTS idx_sessions_updated ON "
    "sessions(updated_at DESC);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS runs (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    session_id      TEXT NOT NULL REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    turn_id         TEXT NOT NULL,\n"
    "    status          TEXT NOT NULL,\n"
    "    started_at      REAL NOT NULL,\n"
    "    completed_at    REAL,\n"
    "    outcome         TEXT,\n"
    "    error_code      TEXT,\n"
    "    usage_json      TEXT,\n"
    "    snapshot_json   TEXT,\n"
    "    retain_history  INTEGER NOT NULL DEFAULT 1\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_runs_session_started\n"
    "    ON runs(session_id, started_at DESC);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS run_events (\n"
    "    run_id          TEXT NOT NULL REFERENCES runs(id) "
    "ON DELETE CASCADE,\n"
    "    sequence        INTEGER NOT NULL,\n"
    "    event_type      TEXT NOT NULL,\n"
    "    payload_json    TEXT NOT NULL,\n"
    "    created_at      REAL NOT NULL,\n"
    "    PRIMARY KEY(run_id, sequence)\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_run_events_created\n"
    "    ON run_events(run_id, sequence);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS vector_deletions (\n"
    "    session_id      TEXT PRIMARY KEY,\n"
    "    created_at      REAL NOT NULL,\n"
    "    attempts        INTEGER NOT NULL DEFAULT 0,\n"
    "    last_error      TEXT\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS "
    "idx_vector_deletions_created\n"
    "    ON vector_deletions(created_at);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS plans (\n"
    "    session_id      TEXT PRIMARY KEY REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    run_id          TEXT,\n"
    "    steps_json      TEXT NOT NULL,\n"
    "    updated_at      REAL NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_plans_run ON "
    "plans(run_id);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS artifacts (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    session_id      TEXT NOT NULL REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    run_id          TEXT,\n"
    "    kind            TEXT NOT NULL,\n"
    "    title           TEXT NOT NULL,\n"
    "    content         TEXT NOT NULL,\n"
    "    metadata_json   TEXT,\n"
    "    created_at      REAL NOT NULL,\n"
    "    updated_at      REAL NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_artifacts_session ON "
    "artifacts(session_id, updated_at DESC);\n"
    "CREATE INDEX IF NOT EXISTS idx_artifacts_run ON "
    "artifacts(run_id);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS approvals (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    session_id      TEXT NOT NULL REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    run_id          TEXT,\n"
    "    turn_id         TEXT,\n"
    "    tool_call_id    TEXT,\n"
    "    kind            TEXT NOT NULL,\n"
    "    summary         TEXT NOT NULL,\n"
    "    decision        TEXT NOT NULL,\n"
    "    decided_by      TEXT NOT NULL DEFAULT "
    "'local-user',\n"
    "    created_at      REAL NOT NULL,\n"
    "    decided_at      REAL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_approvals_run ON "
    "approvals(run_id);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS research_sources (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    session_id      TEXT NOT NULL REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    run_id          TEXT,\n"
    "    url             TEXT NOT NULL,\n"
    "    title           TEXT NOT NULL DEFAULT '',\n"
    "    status          TEXT NOT NULL,\n"
    "    metadata_json   TEXT,\n"
    "    content_hash    TEXT,\n"
    "    retrieved_at    REAL,\n"
    "    error           TEXT,\n"
    "    UNIQUE(session_id, url)\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_sources_session ON "
    "research_sources(session_id, retrieved_at DESC);\n"
    "CREATE INDEX IF NOT EXISTS idx_sources_run ON "
    "research_sources(run_id);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS research_documents (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    source_id       TEXT NOT NULL REFERENCES "
    "research_sources(id) ON DELETE CASCADE,\n"
    "    media_type      TEXT NOT NULL,\n"
    "    content         TEXT NOT NULL,\n"
    "    content_hash    TEXT NOT NULL,\n"
    "    created_at      REAL NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_documents_source ON "
    "research_documents(source_id);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS research_notes (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    session_id      TEXT NOT NULL REFERENCES "
    "sessions(id) ON DELETE CASCADE,\n"
    "    run_id          TEXT,\n"
    "    source_id       TEXT NOT NULL REFERENCES "
    "research_sources(id) ON DELETE CASCADE,\n"
    "    question        TEXT NOT NULL,\n"
    "    excerpt         TEXT NOT NULL,\n"
    "    note            TEXT NOT NULL,\n"
    "    created_at      REAL NOT NULL,\n"
    "    updated_at      REAL NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_notes_session ON "
    "research_notes(session_id, question);\n"
    "CREATE INDEX IF NOT EXISTS idx_notes_run ON "
    "research_notes(run_id);\n"
    "CREATE INDEX IF NOT EXISTS idx_notes_source ON "
    "research_notes(source_id);\n"
    "\n"
    "-- The chat document library. Not tied to a session: a "
    "document is added once\n"
    "-- and stays available to every later conversation, "
    "which is the whole point of\n"
    "-- a library as opposed to the per-turn attachments it "
    "replaces.\n"
    "CREATE TABLE IF NOT EXISTS documents (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    title           TEXT NOT NULL,\n"
    "    source          TEXT NOT NULL,\n"
    "    media_type      TEXT NOT NULL DEFAULT "
    "'text/plain',\n"
    "    byte_size       INTEGER NOT NULL DEFAULT 0,\n"
    "    status          TEXT NOT NULL DEFAULT 'pending',\n"
    "    error           TEXT,\n"
    "    chunk_count     INTEGER NOT NULL DEFAULT 0,\n"
    "    created_at      REAL NOT NULL,\n"
    "    updated_at      REAL NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_documents_created ON "
    "documents(created_at DESC);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS document_chunks (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    document_id     TEXT NOT NULL REFERENCES "
    "documents(id) ON DELETE CASCADE,\n"
    "    ordinal         INTEGER NOT NULL,\n"
    "    text            TEXT NOT NULL,\n"
    "    UNIQUE(document_id, ordinal)\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS "
    "idx_document_chunks_document\n"
    "    ON document_chunks(document_id, ordinal);\n"
    "\n"
    "CREATE TABLE IF NOT EXISTS citations (\n"
    "    id              TEXT PRIMARY KEY,\n"
    "    artifact_id     TEXT NOT NULL REFERENCES "
    "artifacts(id) ON DELETE CASCADE,\n"
    "    source_id       TEXT NOT NULL REFERENCES "
    "research_sources(id) ON DELETE CASCADE,\n"
    "    note_id         TEXT REFERENCES research_notes(id) "
    "ON DELETE SET NULL,\n"
    "    citation_number INTEGER NOT NULL DEFAULT 0,\n"
    "    locator         TEXT,\n"
    "    claim_text      TEXT NOT NULL\n"
    ");\n"
    "CREATE INDEX IF NOT EXISTS idx_citations_source ON "
    "citations(source_id);\n"
    "CREATE INDEX IF NOT EXISTS idx_citations_note ON "
    "citations(note_id);\n"
)


@dataclass
class LibraryPassage:
    """A passage of a page research read before, for the library lookup."""

    url: str
    title: str
    passage: str
    published: str | None
    retrieved_at: float


@dataclass
class SessionRow:
    id: str
    mode: str
    title: str
    created_at: float
    updated_at: float
    message_count: int = 0
    provider_profile_id: str | None = None
    provider_snapshot: dict[str, object] | None = None
    workspace_profile_id: str | None = None
    workspace_snapshot: dict[str, object] | None = None
    permission_snapshot: dict[str, object] | None = None
    context_summary: str | None = None
    requires_rebind: bool = False
    pinned_at: float | None = None
    deleted_at: float | None = None
    project_id: str | None = None
    #: Per-conversation model, effort and system prompt overrides (4.6).
    settings: dict[str, object] | None = None
    active_leaf_id: int | None = None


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
    usage: dict[str, object] | None = None
    snapshot: dict[str, object] | None = None
    retain_history: bool = True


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
    publisher: str | None = None
    author: str | None = None
    published_at: str | None = None
    normalized_url: str | None = None


@dataclass
class ResearchRunStateRow:
    """One research run's pipeline stage and state, for resume."""

    run_id: str
    session_id: str
    stage: str
    state: dict[str, Any]
    basis: str | None
    preset: str | None
    created_at: float
    updated_at: float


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
    claim: str | None = None
    locator: str | None = None


def _document_row(row: sqlite3.Row) -> DocumentRow:
    return DocumentRow(
        id=row["id"],
        title=row["title"],
        source=row["source"],
        media_type=row["media_type"],
        byte_size=int(row["byte_size"]),
        status=row["status"],
        error=row["error"],
        chunk_count=int(row["chunk_count"]),
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
    )


@dataclass
class DocumentRow:
    id: str
    title: str
    source: str
    media_type: str
    byte_size: int
    status: str
    error: str | None
    chunk_count: int
    created_at: float
    updated_at: float


@dataclass
class DocumentChunkRow:
    id: str
    document_id: str
    ordinal: int
    text: str


@dataclass
class CitationRow:
    id: str
    artifact_id: str
    source_id: str
    note_id: str | None
    citation_number: int
    locator: str | None
    claim_text: str


def _storable(parameters: Any) -> Any:
    if not isinstance(parameters, (tuple, list)):
        return parameters
    return [
        well_formed(value) if isinstance(value, str) else value for value in parameters
    ]


class _Connection(sqlite3.Connection):
    """Mends text SQLite cannot take, for every row there is.

    Half of a character pair has no UTF-8 form, and one of them, in a connected app's
    answer, kept a whole turn from being stored, its question included.
    """

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        return super().execute(sql, _storable(parameters))

    def executemany(self, sql: str, parameters: Any, /) -> sqlite3.Cursor:
        return super().executemany(sql, map(_storable, parameters))


def _open(path: Path) -> sqlite3.Connection:
    # check_same_thread=False: every call runs on whichever worker thread is free.
    conn = sqlite3.connect(
        path, timeout=5.0, check_same_thread=False, factory=_Connection
    )
    try:
        ensure_private_file(path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        # What is deleted is overwritten, not only marked as free: the words of a
        # run with history off could be read in the file after it was purged.
        conn.execute("PRAGMA secure_delete = ON")
    except BaseException:
        conn.close()
        raise
    return conn


class _EventWriter:
    """One connection kept open while a run writes its events.

    Every piece of an answer is saved before it is shown. Opening and closing the
    database for each took 7 ms, because the last connection to close also moves
    the write-ahead log into the file; on an open connection the same write, just
    as safe against a power cut, takes 0.5 ms (2026-12-25). It closes when a run
    ends, which also empties the log of what a private run deleted.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None

    def write(self, work: Callable[[sqlite3.Connection], bool]) -> None:
        """Run ``work`` in one transaction; it answers whether more may follow."""

        with self._lock:
            conn = self._conn or _open(self._path)
            self._conn = conn
            more = False
            try:
                with conn:
                    more = work(conn)
            finally:
                if not more:
                    self._close()

    def close(self) -> None:
        with self._lock:
            self._close()

    def _close(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            conn.close()


class SessionStore:
    """Async-friendly wrapper over a SQLite file of sessions and messages."""

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        ensure_private_directory(self._path.parent)
        ensure_private_file(self._path)
        self._events = _EventWriter(self._path)
        # A run that never got to its end leaves the connection open.
        weakref.finalize(self, self._events.close)
        self._init_schema()

    # -- connection helpers ---------------------------------------------------

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # A fresh connection per operation, so none is shared between threads.
        conn = _open(self._path)
        try:
            # sqlite3.Connection's context manager owns the transaction, but it
            # deliberately does not close the handle. Wrap it here so every
            # short-lived operation both commits/rolls back and releases the
            # database resource deterministically.
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            self._reject_newer_schema(conn)
            current = self._schema_version(conn)
            if current < _SCHEMA_VERSION:
                backup_before_upgrade(conn, self._path, current)
            # Refuse future schemas before changing even their journal mode.
            conn.execute("PRAGMA journal_mode = WAL")
            if current == _SCHEMA_VERSION:
                return
            conn.execute("BEGIN IMMEDIATE")
            # Versions before 7 used ad-hoc repairs. Consolidate them into one
            # baseline migration; future upgrades append ordered steps here.
            migrations = (
                (7, self._migrate_to_7),
                (8, self._migrate_to_8),
                (9, self._migrate_to_9),
                (10, self._migrate_to_10),
                (11, self._migrate_to_11),
                (12, self._migrate_to_12),
                (13, self._migrate_to_13),
                (14, self._migrate_to_14),
                (15, self._migrate_to_15),
            )
            for version, apply in migrations:
                if current < version:
                    apply(conn)
                    conn.execute(
                        (
                            "INSERT OR REPLACE INTO schema_meta(key, "
                            "value) VALUES ('schema_version', ?)"
                        ),
                        (str(version),),
                    )
                    current = version

    @staticmethod
    def _schema_version(conn: sqlite3.Connection) -> int:
        if (
            conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_meta'"
            ).fetchone()
            is None
        ):
            return 0
        row = conn.execute(
            "SELECT value FROM schema_meta WHERE key='schema_version'"
        ).fetchone()
        try:
            return int(row[0]) if row else 0
        except (TypeError, ValueError):
            return 0

    def _migrate_to_7(self, conn: sqlite3.Connection) -> None:
        execute_statements(conn, _SCHEMA)
        self._migrate_legacy_sessions(conn)
        self._migrate_run_retention(conn)
        self._migrate_research_citations(conn)
        self._repair_message_sequences(conn)
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS "
            "ux_messages_session_seq ON "
            "messages(session_id, seq)"
        )

    @staticmethod
    def _migrate_to_8(conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS "
            "session_migrations (version INTEGER "
            "PRIMARY KEY, applied_at REAL NOT NULL)"
        )
        conn.executemany(
            (
                "INSERT OR IGNORE INTO "
                "session_migrations(version, applied_at) "
                "VALUES (?, ?)"
            ),
            [(version, time.time()) for version in (7, 8)],
        )

    @staticmethod
    def _migrate_to_9(conn: sqlite3.Connection) -> None:
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
        if "content_parts" not in existing:
            conn.execute("ALTER TABLE messages ADD COLUMN content_parts TEXT")
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (9, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_10(conn: sqlite3.Connection) -> None:
        existing = {row["name"] for row in conn.execute("PRAGMA table_info(messages)")}
        if "incomplete" not in existing:
            conn.execute(
                "ALTER TABLE messages ADD COLUMN incomplete INTEGER NOT NULL DEFAULT 0"
            )
        if "error_code" not in existing:
            conn.execute("ALTER TABLE messages ADD COLUMN error_code TEXT")
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (10, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_11(conn: sqlite3.Connection) -> None:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS model_calls (id TEXT PRIMARY KEY, "
            "run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, "
            "session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, "
            "message_seq INTEGER, started_at REAL NOT NULL, payload_json TEXT NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_model_calls_run "
            "ON model_calls(run_id, started_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_model_calls_message "
            "ON model_calls(session_id, message_seq, started_at)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (11, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_12(conn: sqlite3.Connection) -> None:
        """Chat mode: branches, kept thinking, pins, soft delete, search, projects.

        Existing conversations become single-branch trees, and the search
        indexes are filled from what is already stored.
        """

        def add(table: str, columns: dict[str, str]) -> None:
            existing = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for name, definition in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

        add("messages", {"parent_id": "INTEGER", "reasoning": "TEXT", "run_id": "TEXT"})
        add(
            "sessions",
            {
                "active_leaf_id": "INTEGER",
                "pinned_at": "REAL",
                "deleted_at": "REAL",
                "project_id": "TEXT",
                "settings_json": "TEXT",
            },
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_messages_parent "
            "ON messages(session_id, parent_id)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sessions_project ON sessions(project_id)"
        )
        tree.backfill(conn)
        execute_statements(conn, catalog.CATALOG_SCHEMA)
        execute_statements(conn, catalog.SEARCH_SCHEMA)
        catalog.backfill_search(conn)
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (12, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_13(conn: sqlite3.Connection) -> None:
        """Research: the evidence model and resumable run state (ADR-030).

        Sources gain publisher, author, publication date and a normalized URL
        (deduplication); notes gain the claim and where in the source it sits.
        ``research_runs`` keeps each run's stage and state so an interrupted
        run can resume.
        """

        def add(table: str, columns: dict[str, str]) -> None:
            existing = {
                row["name"] for row in conn.execute(f"PRAGMA table_info({table})")
            }
            for name, definition in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")

        add(
            "research_sources",
            {
                "publisher": "TEXT",
                "author": "TEXT",
                "published_at": "TEXT",
                "normalized_url": "TEXT",
            },
        )
        add("research_notes", {"claim": "TEXT", "locator": "TEXT"})
        conn.execute(
            "UPDATE research_sources SET normalized_url = url "
            "WHERE normalized_url IS NULL"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sources_normalized "
            "ON research_sources(session_id, normalized_url)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sources_hash "
            "ON research_sources(session_id, content_hash)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS research_runs ("
            "run_id TEXT PRIMARY KEY, "
            "session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE, "
            "stage TEXT NOT NULL, state_json TEXT NOT NULL, "
            "basis TEXT, preset TEXT, "
            "created_at REAL NOT NULL, updated_at REAL NOT NULL)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_research_runs_session "
            "ON research_runs(session_id, updated_at DESC)"
        )
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (13, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_14(conn: sqlite3.Connection) -> None:
        """Projects in the sidebar of every mode: each remembers the mode it
        was created in. Projects made before this were made on the Chat home."""

        existing = {row["name"] for row in conn.execute("PRAGMA table_info(projects)")}
        if "origin_mode" not in existing:
            conn.execute(
                "ALTER TABLE projects ADD COLUMN origin_mode TEXT NOT NULL "
                "DEFAULT 'chat'"
            )
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (14, ?)",
            (time.time(),),
        )

    @staticmethod
    def _migrate_to_15(conn: sqlite3.Connection) -> None:
        """Research's library: every page read before, searchable, so a new
        run can reuse what is still fresh instead of fetching it again."""

        execute_statements(conn, _RESEARCH_LIBRARY_SCHEMA)
        conn.execute("DELETE FROM research_documents_fts")
        conn.execute(
            "INSERT INTO research_documents_fts(rowid, content) "
            "SELECT rowid, content FROM research_documents"
        )
        conn.execute(
            "INSERT OR IGNORE INTO session_migrations(version, applied_at) "
            "VALUES (15, ?)",
            (time.time(),),
        )

    @staticmethod
    def _reject_newer_schema(conn: sqlite3.Connection) -> None:
        """Refuse a database a newer build wrote, before touching a single row.

        The stamp below has always been written and never read, so an older
        build opening a newer database carried on in silence: ``CREATE TABLE IF
        NOT EXISTS`` no-ops, unknown columns are ignored, and writes land
        against a schema this code cannot interpret. This store holds the
        transcripts, so that silence costs a user their history. The settings
        store has fenced its own schema from the start; this mirrors it.

        Strictly one-directional. An older stamp is the ordinary upgrade path
        and a missing one is every pre-``schema_meta`` install, so both fall
        through to the migrations below. A stamp that is not an integer is not
        evidence of anything and must not lock anyone out of their own data.
        """

        try:
            row = conn.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
        except sqlite3.DatabaseError:
            # No `schema_meta` yet: a fresh file, or an install predating it.
            return
        if row is None:
            return
        try:
            found = int(row[0])
        except (TypeError, ValueError):
            return
        if found > _SCHEMA_VERSION:
            raise SessionStoreError(
                f"Your tasks and sessions were saved by a newer version of "
                f"Flow (schema {found}); this build supports schema "
                f"{_SCHEMA_VERSION}. Update Flow to open it. Nothing has "
                f"been modified."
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
                "ALTER TABLE citations ADD COLUMN "
                "citation_number INTEGER NOT NULL "
                "DEFAULT 0"
            )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_citations_artifact "
            "ON citations(artifact_id, citation_number, id)"
        )

    @staticmethod
    def _migrate_run_retention(conn: sqlite3.Connection) -> None:
        """Preserve existing replay behavior while adding per-run privacy state."""

        existing = {row["name"] for row in conn.execute("PRAGMA table_info(runs)")}
        if "retain_history" not in existing:
            conn.execute(
                "ALTER TABLE runs ADD COLUMN retain_history INTEGER NOT NULL DEFAULT 1"
            )

    @staticmethod
    def _repair_message_sequences(conn: sqlite3.Connection) -> None:
        """Preserve and re-sequence prototype histories that contain duplicate seqs.

        Early WebSocket tasks could append concurrently. Ordering by the old seq
        and insertion id retains their best available chronology before the new
        uniqueness constraint prevents the race from recurring.
        """
        duplicates = conn.execute(
            "SELECT 1 FROM messages GROUP BY "
            "session_id, seq HAVING COUNT(*) > 1 "
            "LIMIT 1"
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
            conn.execute(
                "UPDATE messages SET seq = -id WHERE session_id=?", (session_id,)
            )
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
        provider_snapshot: dict[str, object] | None,
        workspace_profile_id: str | None,
        workspace_snapshot: dict[str, object] | None,
        permission_snapshot: dict[str, object] | None,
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
                    json.dumps(provider_snapshot)
                    if provider_snapshot is not None
                    else None,
                    workspace_profile_id,
                    json.dumps(workspace_snapshot)
                    if workspace_snapshot is not None
                    else None,
                    json.dumps(permission_snapshot)
                    if permission_snapshot is not None
                    else None,
                    int(requires_rebind),
                ),
            )
        return session_id

    @staticmethod
    def _row_values(
        session_id: str, seq: int, message: ChatMessage, now: float
    ) -> tuple[object, ...]:
        """One message flattened into INSERT parameter order."""
        content = message.content
        if isinstance(content, list):
            # Written out as JSON here, before the connection could mend it.
            content = [
                part.model_copy(update={"text": well_formed(part.text)})
                if isinstance(part, TextPart)
                else part
                for part in content
            ]
        return (
            session_id,
            seq,
            message.role,
            content_text(content) if isinstance(content, list) else content,
            json.dumps([tc.__dict__ for tc in message.tool_calls])
            if message.tool_calls
            else None,
            message.tool_call_id,
            message.name,
            now,
            parts_json(content) if isinstance(content, list) else None,
            int(message.incomplete),
            message.error_code,
            message.display_reasoning,
        )

    def _append_many_sync(
        self, session_id: str, messages: list[ChatMessage], run_id: str | None = None
    ) -> None:
        """Write a batch of messages in **one** connection and one transaction.

        The naive shape — loop and call a single-message append — cost one
        `sqlite3.connect()`, one `PRAGMA`, one `MAX(seq)` scan, one redundant
        `UPDATE sessions`, and one thread hop *per message*. For a typical
        16-message turn that measured **112 ms**; batched it is **6.1 ms** (18x),
        and 18 connections become 1.
        """
        if not messages:
            return
        now = time.time()
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if run_id is not None:
                restored = recovery.restored_before(conn, session_id, run_id, messages)
                if restored:
                    self._take_back(conn, session_id, restored)
            self._insert_messages(conn, session_id, messages, run_id, now)
            conn.execute(
                "UPDATE sessions SET updated_at = ? WHERE id = ?", (now, session_id)
            )

    @staticmethod
    def _take_back(
        conn: sqlite3.Connection, session_id: str, restored: list[tree.PathEntry]
    ) -> None:
        """Remove the end of a task as shown, for what holds all of it."""

        first = conn.execute(
            "SELECT parent_id FROM messages WHERE id = ?", (restored[0].id,)
        ).fetchone()
        tree.set_active_leaf(conn, session_id, first["parent_id"])
        conn.executemany(
            "DELETE FROM messages WHERE id = ?", [(entry.id,) for entry in restored]
        )

    def _insert_messages(
        self,
        conn: sqlite3.Connection,
        session_id: str,
        messages: list[ChatMessage],
        run_id: str | None,
        now: float,
    ) -> None:
        """Continue the active branch: each message's parent is the leaf, and it
        becomes the new leaf. The caller owns the transaction."""

        row = conn.execute(
            (
                "SELECT COALESCE(MAX(seq), -1) + 1 AS "
                "next FROM messages WHERE session_id = ?"
            ),
            (session_id,),
        ).fetchone()
        start = row["next"]
        parent = tree.active_leaf(conn, session_id)
        for index, message in enumerate(messages):
            cursor = conn.execute(
                "INSERT INTO messages "
                "(session_id, seq, role, content, "
                "tool_calls, tool_call_id, name, "
                "created_at, content_parts, incomplete, error_code, reasoning, "
                "parent_id, run_id) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *self._row_values(session_id, start + index, message, now),
                    parent,
                    run_id,
                ),
            )
            parent = cursor.lastrowid
        tree.set_active_leaf(conn, session_id, parent)

    def _append_sync(self, session_id: str, message: ChatMessage) -> None:
        self._append_many_sync(session_id, [message])

    def _path_sync(self, session_id: str) -> list[tree.PathEntry]:
        with self._connect() as conn:
            return tree.active_path(conn, session_id)

    def _messages_sync(self, session_id: str) -> list[ChatMessage]:
        """The active branch, oldest first: what the model sees and is shown."""

        messages: list[ChatMessage] = []
        for entry in self._path_sync(session_id):
            entry.message.display_reasoning = entry.reasoning
            messages.append(entry.message)
        return messages

    def _begin_branch_sync(self, session_id: str, seq: int) -> list[tree.PathEntry]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            tree.begin_branch(conn, session_id, seq)
            return tree.active_path(conn, session_id)

    def _select_branch_sync(self, session_id: str, seq: int) -> list[tree.PathEntry]:
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            tree.select_branch(conn, session_id, seq)
            return tree.active_path(conn, session_id)

    # One definition of the session projection, used by both readers below.
    _SESSION_SELECT = (
        "SELECT s.*, (SELECT COUNT(*) FROM messages m WHERE m.session_id = s.id) AS n "
        "FROM sessions s"
    )

    @staticmethod
    def _to_session_row(r: sqlite3.Row) -> SessionRow:
        def parsed(column: str) -> dict[str, object] | None:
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
            pinned_at=r["pinned_at"],
            deleted_at=r["deleted_at"],
            project_id=r["project_id"],
            settings=parsed("settings_json"),
            active_leaf_id=r["active_leaf_id"],
        )

    def _sessions_sync(
        self,
        limit: int,
        project_id: str | None = None,
        in_project: bool | None = None,
        modes: Sequence[str] | None = None,
        before: tuple[float, str | None] | None = None,
    ) -> list[SessionRow]:
        clauses = ["s.deleted_at IS NULL"]
        args: list[object] = []
        if project_id is not None:
            clauses.append("s.project_id = ?")
            args.append(project_id)
        elif in_project is not None:
            clauses.append(f"s.project_id IS {'NOT ' if in_project else ''}NULL")
        if modes is not None:
            clauses.append(f"s.mode IN ({', '.join('?' for _ in modes)})")
            args.extend(modes)
        if before is not None:
            updated_at, last_id = before
            # The clock is coarse enough on Windows for two rows to share a
            # time, so the id settles which of them a page has already shown.
            if last_id is None:
                clauses.append("s.updated_at < ?")
                args.append(updated_at)
            else:
                clauses.append("(s.updated_at < ? OR (s.updated_at = ? AND s.id < ?))")
                args.extend((updated_at, updated_at, last_id))
        with self._connect() as conn:
            rows = conn.execute(
                f"{self._SESSION_SELECT} WHERE {' AND '.join(clauses)} "
                "ORDER BY s.updated_at DESC, s.id DESC LIMIT ?",
                (*args, limit),
            ).fetchall()
        return [self._to_session_row(r) for r in rows]

    def _set_title_sync(
        self, session_id: str, title: str, replacing: str | None
    ) -> bool:
        with self._connect() as conn:
            changed = conn.execute(
                "UPDATE sessions SET title = ?1 "
                "WHERE id = ?2 AND (?3 IS NULL OR title = ?3)",
                (title, session_id, replacing),
            )
        return changed.rowcount > 0

    def _get_session_sync(
        self, session_id: str, include_deleted: bool = False
    ) -> SessionRow | None:
        # A conversation in its undo window is gone as far as everything but
        # the restore path is concerned.
        deleted_clause = "" if include_deleted else " AND s.deleted_at IS NULL"
        with self._connect() as conn:
            r = conn.execute(
                f"{self._SESSION_SELECT} WHERE s.id = ?{deleted_clause}", (session_id,)
            ).fetchone()
        return None if r is None else self._to_session_row(r)

    def _soft_delete_sync(self, session_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE sessions SET deleted_at = ? "
                "WHERE id = ? AND deleted_at IS NULL",
                (time.time(), session_id),
            )
        return cursor.rowcount > 0

    def _restore_sync(self, session_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE sessions SET deleted_at = NULL WHERE id = ? "
                "AND deleted_at IS NOT NULL",
                (session_id,),
            )
        return cursor.rowcount > 0

    def _purge_deleted_sync(self, older_than: float) -> list[str]:
        """Permanently remove conversations whose undo window has passed."""

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM sessions WHERE deleted_at IS NOT NULL "
                "AND deleted_at < ?",
                (older_than,),
            ).fetchall()
        purged = [str(row["id"]) for row in rows]
        for session_id in purged:
            self._delete_sync(session_id)
        return purged

    def _delete_sync(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO vector_deletions (session_id, created_at) VALUES (?, ?) "
                "ON CONFLICT(session_id) DO NOTHING",
                (session_id, time.time()),
            )
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))

    def _prune_older_than_sync(self, cutoff: float) -> list[str]:
        """Delete sessions whose last activity is older than ``cutoff``, oldest
        first, for about a second. The caller asks again for the rest, until none is
        returned.

        A pinned one stays: pinning is how the user says to keep it.

        Other writes wait five seconds for the database and are then refused, which
        cost a run its answer. So each task goes in transactions of its own, and
        after each one the others have as long as it took to come in between.
        """

        removed: list[str] = []
        began = time.monotonic()
        while not removed or time.monotonic() - began < _PRUNE_CALL_S:
            step = time.monotonic()
            session_id, whole = self._prune_step(cutoff)
            if session_id is None:
                break
            if whole:
                removed.append(session_id)
            time.sleep(time.monotonic() - step)
        return removed

    def _prune_step(self, cutoff: float) -> tuple[str | None, bool]:
        """Delete the oldest session past ``cutoff``, or only a part of a long event
        log of its: which session, if any, and whether it is gone.

        Each step looks again at what is old enough: a task the user has gone back to
        since is kept. The events are only for a window that comes back to a run.

        Foreign-key cascades remove runs, plans, approvals, artifacts, and research
        provenance in the same transaction. The IDs let the vector store remove the
        corresponding semantic memories.
        """

        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id FROM sessions WHERE updated_at < ? AND pinned_at IS NULL "
                "ORDER BY updated_at LIMIT 1",
                (float(cutoff),),
            ).fetchone()
            if row is None:
                return None, False
            session_id = str(row["id"])
            events = conn.execute(
                "DELETE FROM run_events WHERE rowid IN (SELECT e.rowid "
                "FROM run_events AS e JOIN runs AS r ON r.id = e.run_id "
                "WHERE r.session_id = ? LIMIT ?)",
                (session_id, _PRUNE_EVENTS),
            )
            if events.rowcount >= _PRUNE_EVENTS:
                return session_id, False
            conn.execute(
                "INSERT INTO vector_deletions (session_id, created_at) VALUES (?, ?) "
                "ON CONFLICT(session_id) DO NOTHING",
                (session_id, time.time()),
            )
            conn.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
        return session_id, True

    def _vector_deletions_sync(self, limit: int) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT session_id FROM vector_deletions ORDER BY created_at LIMIT ?",
                (max(1, min(limit, 1_000)),),
            ).fetchall()
        return [str(row["session_id"]) for row in rows]

    def _complete_vector_deletion_sync(self, session_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM vector_deletions WHERE session_id=?", (session_id,)
            )

    def _fail_vector_deletion_sync(self, session_id: str, error: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE vector_deletions SET attempts=attempts+1, last_error=? "
                "WHERE session_id=?",
                (error[:2_000], session_id),
            )

    def _update_session_sync(self, session_id: str, fields: dict[str, object]) -> bool:
        allowed = {
            "mode",
            "title",
            "provider_profile_id",
            "provider_snapshot",
            "workspace_profile_id",
            "workspace_snapshot",
            "permission_snapshot",
            "context_summary",
            "requires_rebind",
            "pinned_at",
            "project_id",
            "settings_json",
        }
        values: dict[str, object] = {}
        for key, value in fields.items():
            if key not in allowed:
                continue
            if (key.endswith("_snapshot") or key == "settings_json") and isinstance(
                value, dict
            ):
                value = json.dumps(value)
            if key == "requires_rebind":
                value = int(bool(value))
            values[key] = value
        if not values:
            return False
        # Naming, pinning or filing a conversation, or turning research on in it, is
        # not activity in it; leave its place in the recency order alone.
        if set(values) - {
            "title",
            "pinned_at",
            "project_id",
            "requires_rebind",
            "mode",
        }:
            values["updated_at"] = time.time()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self._connect() as conn:
            if "mode" in values:
                # A private run keeps no snapshot, so its calls are counted under the
                # task's mode: note which that was, before it is another.
                conn.execute(
                    "UPDATE runs SET usage_json = json_set(coalesce(usage_json, '{}'), "
                    "'$.mode', (SELECT mode FROM sessions WHERE id = runs.session_id)) "
                    "WHERE session_id = ? AND snapshot_json IS NULL "
                    "AND json_extract(usage_json, '$.mode') IS NULL",
                    (session_id,),
                )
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
        snapshot: dict[str, object] | None,
        retain_history: bool,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs "
                "(id, session_id, turn_id, status, "
                "started_at, snapshot_json, "
                "retain_history) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    run_id,
                    session_id,
                    turn_id,
                    "planning",
                    now,
                    json.dumps(snapshot) if snapshot is not None else None,
                    int(retain_history),
                ),
            )
            # A finished run's frames are only ever replayed to a window that
            # comes back to it, and that is the newest one. Kept for good, every
            # streamed word of every answer stayed in the database twice over.
            # The last one stays: another window may still be reading its end.
            conn.execute(
                "DELETE FROM run_events WHERE run_id IN ("
                "SELECT id FROM runs WHERE session_id=? AND completed_at IS NOT NULL "
                "ORDER BY started_at DESC LIMIT -1 OFFSET 1)",
                (session_id,),
            )
            # Starting/resuming a run is session activity even when transcript
            # retention is disabled. Without this touch, lazy retention could
            # prune an old session while its newly started run is still active.
            conn.execute(
                "UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id)
            )

    def _finish_run_sync(
        self,
        run_id: str,
        status: str,
        outcome: str | None,
        error_code: str | None,
        usage: dict[str, object] | None,
    ) -> None:
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status=?, "
                "completed_at=?, outcome=?, "
                "error_code=?, usage_json=? "
                "WHERE id=? AND completed_at IS NULL",
                (
                    status,
                    time.time(),
                    outcome,
                    error_code,
                    json.dumps(usage) if usage is not None else None,
                    run_id,
                ),
            )
            if cursor.rowcount != 1:
                raise SessionStoreError(
                    f"run '{run_id}' does not exist or has "
                    f"already reached a terminal "
                    f"state"
                )
            # Non-retained content exists only while a run is active so a
            # detached renderer can reconnect. Completion turns the durable
            # record into metadata-only state in the same transaction.
            retained = conn.execute(
                "SELECT retain_history FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if retained is not None and not bool(retained["retain_history"]):
                self._purge_run_content(conn, run_id)
        self._events.close()

    @staticmethod
    def _purge_run_content(conn: sqlite3.Connection, run_id: str) -> None:
        """Remove every run-owned content row while preserving run metadata.

        Research sources are session-level and may be reused by a retained run.
        Delete only sources attributed to this run that no surviving note or
        citation references; their extracted documents then cascade with them.
        New private runs do not persist research provenance at all, but this
        guarded cleanup also repairs rows written by an interrupted older build.
        """

        conn.execute("DELETE FROM run_events WHERE run_id=?", (run_id,))
        conn.execute("DELETE FROM plans WHERE run_id=?", (run_id,))
        conn.execute("DELETE FROM approvals WHERE run_id=?", (run_id,))
        # Deleting artifacts first cascades their citations, which may make a
        # source eligible for the guarded cleanup below.
        conn.execute("DELETE FROM artifacts WHERE run_id=?", (run_id,))
        conn.execute("DELETE FROM research_notes WHERE run_id=?", (run_id,))
        conn.execute(
            "DELETE FROM research_sources WHERE run_id=? "
            "AND NOT EXISTS (SELECT 1 FROM research_notes "
            "WHERE source_id=research_sources.id) "
            "AND NOT EXISTS (SELECT 1 FROM citations "
            "WHERE source_id=research_sources.id)",
            (run_id,),
        )
        # A source that survives only because retained history references it is
        # now owned by that retained history, not by the purged private run.
        conn.execute(
            "UPDATE research_sources SET run_id=NULL WHERE run_id=?",
            (run_id,),
        )
        conn.execute("UPDATE runs SET snapshot_json=NULL WHERE id=?", (run_id,))

    def _scrub_run_content_sync(self, run_id: str) -> None:
        """Best-effort privacy fallback when lifecycle finalization cannot commit.

        This deliberately leaves the run incomplete so startup reconciliation can
        record an interrupted outcome later.  Its only responsibility is making
        sure a private run does not keep content merely because the terminal
        metadata update failed.
        """

        with self._connect() as conn:
            row = conn.execute(
                "SELECT retain_history FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if row is None:
                raise SessionStoreError(f"run '{run_id}' does not exist")
            if bool(row["retain_history"]):
                raise SessionStoreError(f"refusing to scrub retained run '{run_id}'")
            self._purge_run_content(conn, run_id)

    def _interrupt_incomplete_runs_sync(self) -> int:
        """Reconcile runs that lost their owning process after a crash/restart."""

        now = time.time()
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE runs SET status='failed', completed_at=?, "
                "outcome='interrupted', error_code='backend_restarted' "
                "WHERE completed_at IS NULL",
                (now,),
            )
            # Also repairs a process that stopped after marking a private run
            # terminal but before its content purge completed.
            private_runs = conn.execute(
                "SELECT id FROM runs AS r "
                "WHERE retain_history=0 AND completed_at IS NOT NULL AND ("
                "snapshot_json IS NOT NULL "
                "OR EXISTS (SELECT 1 FROM run_events WHERE run_id=r.id) "
                "OR EXISTS (SELECT 1 FROM plans WHERE run_id=r.id) "
                "OR EXISTS (SELECT 1 FROM approvals WHERE run_id=r.id) "
                "OR EXISTS (SELECT 1 FROM artifacts WHERE run_id=r.id) "
                "OR EXISTS (SELECT 1 FROM research_notes WHERE run_id=r.id) "
                "OR EXISTS (SELECT 1 FROM research_sources WHERE run_id=r.id)"
                ")"
            ).fetchall()
            for row in private_runs:
                self._purge_run_content(conn, str(row["id"]))
        self._recover_cut_off_runs(now)
        return cursor.rowcount

    def _recover_cut_off_runs(self, started: float) -> None:
        """Give each task back the question and the work of a run that was cut off.

        What says a run still needs it is that it has no messages, written with its
        id in one transaction: a second start finds them and adds nothing, and one
        that is cut off itself is tried again. A task that cannot be read is no
        reason to keep Flow from opening.
        """

        with self._connect() as conn:
            runs = [str(row["id"]) for row in recovery.cut_off_runs(conn, started)]
        for run_id in runs:
            try:
                with self._connect() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    # Asked again now that nobody else can write: a second Flow
                    # starting on the same data reads the same list.
                    for run in recovery.cut_off_runs(conn, started, run_id):
                        messages = recovery.rebuild(conn, run)
                        if messages:
                            # When it was cut off, not now: starting Flow is no
                            # activity in the task.
                            self._insert_messages(
                                conn,
                                str(run["session_id"]),
                                messages,
                                run_id,
                                run["cut_off_at"],
                            )
            except (sqlite3.Error, ValueError):
                _log.warning(
                    "Could not restore what a cut-off run had written", exc_info=True
                )

    def _prune_empty_sessions_sync(self, older_than_seconds: float) -> int:
        """Delete conversations that were created but never used.

        A first prompt creates its session before it is sent, so a send that
        fails in between leaves an "(untitled)" conversation with nothing in it,
        and nothing ever removed one. Only a session with no title, no message,
        no run (a private run still leaves one), and no other row of any kind
        qualifies, and only once it is old enough that no send can still be on
        its way to it. A file attached to a prompt not sent yet makes the task its
        own: the typed text waits in the window under the task's id.
        """

        cutoff = time.time() - max(0.0, older_than_seconds)
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM sessions AS s "
                "WHERE s.title='' AND s.created_at < ? "
                "AND NOT EXISTS (SELECT 1 FROM messages WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM runs WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM plans WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM approvals WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM artifacts WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM research_sources WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM research_notes WHERE session_id=s.id) "
                "AND NOT EXISTS (SELECT 1 FROM attachments WHERE session_id=s.id)",
                (cutoff,),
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
        def parsed(value: str | None) -> dict[str, object] | None:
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
            retain_history=bool(r["retain_history"]),
        )

    def _runs_sync(self, session_id: str, limit: int) -> list[RunRow]:
        with self._connect() as conn:
            rows = conn.execute(
                (
                    "SELECT * FROM runs WHERE session_id=? "
                    "ORDER BY started_at DESC LIMIT ?"
                ),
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
        def write(conn: sqlite3.Connection) -> bool:
            run = conn.execute(
                "SELECT completed_at, retain_history FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            going = run is not None and run["completed_at"] is None
            if run is not None and not going and not bool(run["retain_history"]):
                return False
            conn.execute(
                "INSERT OR REPLACE INTO run_events "
                "(run_id, sequence, event_type, payload_json, created_at) "
                "VALUES (?,?,?,?,?)",
                (run_id, sequence, event_type, json.dumps(payload), created_at),
            )
            return going

        self._events.write(write)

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

    def _prune_run_events_sync(self, limit: int) -> int:
        """Drop the frames of runs that nothing can replay any more, for what
        was written before starting a run did it (``_create_run_sync``).

        At most ``limit`` runs' worth, so a long history does not keep the
        database busy for the whole of a launch. The next call goes on.
        """

        with self._connect() as conn:
            stale = [
                str(row["id"])
                for row in conn.execute(
                    "SELECT id FROM (SELECT id, ROW_NUMBER() OVER ("
                    "PARTITION BY session_id ORDER BY started_at DESC) AS place "
                    "FROM runs WHERE completed_at IS NOT NULL) AS r "
                    "WHERE place > 1 AND EXISTS ("
                    "SELECT 1 FROM run_events WHERE run_id = r.id) LIMIT ?",
                    (limit,),
                )
            ]
        for run_id in stale:
            # One at a time: a large backlog must not hold the database for as
            # long as another write is willing to wait.
            with self._connect() as conn:
                conn.execute("DELETE FROM run_events WHERE run_id=?", (run_id,))
        return len(stale)

    def _has_run_event_sync(self, run_id: str, event_type: str) -> bool:
        with self._connect() as conn:
            return (
                conn.execute(
                    "SELECT 1 FROM run_events WHERE run_id=? AND event_type=? LIMIT 1",
                    (run_id, event_type),
                ).fetchone()
                is not None
            )

    def _save_plan_sync(
        self, session_id: str, run_id: str | None, steps: list[dict[str, Any]]
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO plans (session_id, run_id, "
                "steps_json, updated_at) VALUES "
                "(?,?,?,?) "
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
                "(id, session_id, run_id, turn_id, "
                "tool_call_id, kind, summary, decision, "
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
                "(id, session_id, run_id, kind, title, "
                "content, metadata_json, created_at, "
                "updated_at) "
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
            conn.execute(
                "UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id)
            )
            row = conn.execute(
                "SELECT * FROM artifacts WHERE id=?", (artifact_id,)
            ).fetchone()
        assert row is not None
        return self._to_artifact_row(row)

    def _artifact_sync(self, artifact_id: str) -> ArtifactRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM artifacts WHERE id=?", (artifact_id,)
            ).fetchone()
        return None if row is None else self._to_artifact_row(row)

    def _artifacts_sync(self, session_id: str, limit: int) -> list[ArtifactRow]:
        with self._connect() as conn:
            rows = conn.execute(
                (
                    "SELECT * FROM artifacts WHERE "
                    "session_id=? ORDER BY updated_at DESC "
                    "LIMIT ?"
                ),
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
            publisher=row["publisher"],
            author=row["author"],
            published_at=row["published_at"],
            normalized_url=row["normalized_url"],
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
        publisher: str | None = None,
        author: str | None = None,
        published_at: str | None = None,
        normalized_url: str | None = None,
    ) -> ResearchSourceRow:
        if not source_id or not session_id or not url or not status:
            raise ValueError("source_id, session_id, url, and status are required")
        with self._connect() as conn:
            by_id = conn.execute(
                "SELECT id, session_id, url FROM research_sources WHERE id=?",
                (source_id,),
            ).fetchone()
            if by_id is not None and (
                by_id["session_id"] != session_id or by_id["url"] != url
            ):
                raise ValueError(
                    "a research source ID cannot be moved to another session or URL"
                )
            by_url = conn.execute(
                "SELECT id FROM research_sources WHERE session_id=? AND url=?",
                (session_id, url),
            ).fetchone()
            # URL is the natural identity within a session. Reuse the existing
            # ID so refreshing a source cannot orphan its documents and notes.
            # The same page under another spelling (normalized URL) or at
            # another address (identical content) is the same source too.
            if by_url is None and by_id is None:
                for column, value in (
                    ("normalized_url", normalized_url),
                    ("content_hash", content_hash),
                ):
                    if not value:
                        continue
                    by_url = conn.execute(
                        f"SELECT id FROM research_sources "
                        f"WHERE session_id=? AND {column}=? LIMIT 1",
                        (session_id, value),
                    ).fetchone()
                    if by_url is not None:
                        break
            effective_id = by_url["id"] if by_url is not None else source_id
            conn.execute(
                "INSERT INTO research_sources "
                "(id, session_id, run_id, url, title, "
                "status, metadata_json, content_hash, "
                "retrieved_at, error, publisher, author, published_at, "
                "normalized_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "run_id=excluded.run_id, "
                "title=excluded.title, "
                "status=excluded.status, metadata_json=excluded.metadata_json, "
                "content_hash=excluded.content_hash, "
                "retrieved_at=excluded.retrieved_at, "
                "error=excluded.error, "
                "publisher=COALESCE(excluded.publisher, publisher), "
                "author=COALESCE(excluded.author, author), "
                "published_at=COALESCE(excluded.published_at, published_at), "
                "normalized_url=COALESCE(normalized_url, excluded.normalized_url)",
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
                    publisher,
                    author,
                    published_at,
                    normalized_url or url,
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

    def _research_sources_sync(
        self, session_id: str, limit: int
    ) -> list[ResearchSourceRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_sources WHERE session_id=? "
                "ORDER BY COALESCE(retrieved_at, 0) DESC, id ASC LIMIT ?",
                (session_id, max(1, min(limit, 1_000))),
            ).fetchall()
        return [self._to_research_source_row(row) for row in rows]

    def _delete_research_source_sync(self, source_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM research_sources WHERE id=?", (source_id,)
            )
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
            raise ValueError(
                "research document content hash does not match its content"
            )
        with self._connect() as conn:
            existing = conn.execute(
                "SELECT source_id FROM research_documents WHERE id=?", (document_id,)
            ).fetchone()
            if existing is not None and existing["source_id"] != source_id:
                raise ValueError(
                    "a research document ID cannot be moved to another source"
                )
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
            cursor = conn.execute(
                "DELETE FROM research_documents WHERE id=?", (document_id,)
            )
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
            claim=row["claim"],
            locator=row["locator"],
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
        claim: str | None = None,
        locator: str | None = None,
    ) -> ResearchNoteRow:
        if not note_id or not session_id or not source_id or not excerpt or not note:
            raise ValueError(
                "note_id, session_id, source_id, excerpt, and note are required"
            )
        now = time.time()
        with self._connect() as conn:
            source = conn.execute(
                "SELECT session_id FROM research_sources WHERE id=?", (source_id,)
            ).fetchone()
            if source is None:
                raise ValueError("research note source does not exist")
            if source["session_id"] != session_id:
                raise ValueError(
                    "research notes must belong to the same session as their source"
                )
            existing = conn.execute(
                "SELECT session_id, source_id FROM research_notes WHERE id=?",
                (note_id,),
            ).fetchone()
            if existing is not None and (
                existing["session_id"] != session_id
                or existing["source_id"] != source_id
            ):
                raise ValueError(
                    "a research note ID cannot be moved to another session or source"
                )
            conn.execute(
                "INSERT INTO research_notes "
                "(id, session_id, run_id, source_id, "
                "question, excerpt, note, created_at, "
                "updated_at, claim, locator) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "run_id=excluded.run_id, "
                "question=excluded.question, "
                "excerpt=excluded.excerpt, "
                "note=excluded.note, updated_at=excluded.updated_at, "
                "claim=excluded.claim, locator=excluded.locator",
                (
                    note_id,
                    session_id,
                    run_id,
                    source_id,
                    question,
                    excerpt,
                    note,
                    now,
                    now,
                    claim if claim is not None else note,
                    locator,
                ),
            )
            row = conn.execute(
                "SELECT * FROM research_notes WHERE id=?", (note_id,)
            ).fetchone()
        assert row is not None
        return self._to_research_note_row(row)

    def _research_note_sync(self, note_id: str) -> ResearchNoteRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_notes WHERE id=?", (note_id,)
            ).fetchone()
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
                locator = (
                    str(locator_value)[:500] if locator_value is not None else None
                )
                claim_text = str(value.get("claim_text") or "").strip()[:4_000]
                if (
                    not citation_id
                    or not source_id
                    or citation_number < 1
                    or not claim_text
                ):
                    raise ValueError(
                        "citation id, source, positive number, "
                        "and claim text are required"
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
                "(id, artifact_id, source_id, note_id, "
                "citation_number, locator, claim_text) "
                "VALUES (?,?,?,?,?,?,?)",
                [
                    (
                        citation_id,
                        artifact_id,
                        source_id,
                        note_id,
                        number,
                        locator,
                        claim,
                    )
                    for (
                        citation_id,
                        source_id,
                        note_id,
                        number,
                        locator,
                        claim,
                    ) in validated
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
        provider_snapshot: dict[str, object] | None = None,
        workspace_profile_id: str | None = None,
        workspace_snapshot: dict[str, object] | None = None,
        permission_snapshot: dict[str, object] | None = None,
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

    async def append_many(
        self,
        session_id: str,
        messages: list[ChatMessage],
        *,
        run_id: str | None = None,
    ) -> None:
        """Persist a batch — one connection, one transaction, one thread hop.

        ``run_id`` ties the messages to the run that wrote them, so an answer
        can show that run's usage and cost.
        """
        await asyncio.to_thread(
            self._append_many_sync, session_id, list(messages), run_id
        )

    async def messages(self, session_id: str) -> list[ChatMessage]:
        return await asyncio.to_thread(self._messages_sync, session_id)

    async def path(self, session_id: str) -> list[tree.PathEntry]:
        """The active branch with each message's seq and sibling position."""
        return await asyncio.to_thread(self._path_sync, session_id)

    async def begin_branch(self, session_id: str, seq: int) -> list[tree.PathEntry]:
        """Point the next prompt at a sibling of prompt ``seq``; returns the prefix."""
        return await asyncio.to_thread(self._begin_branch_sync, session_id, seq)

    async def select_branch(self, session_id: str, seq: int) -> list[tree.PathEntry]:
        return await asyncio.to_thread(self._select_branch_sync, session_id, seq)

    async def sessions(
        self,
        limit: int = 50,
        *,
        project_id: str | None = None,
        in_project: bool | None = None,
        modes: Sequence[str] | None = None,
        before: tuple[float, str | None] | None = None,
    ) -> list[SessionRow]:
        """Conversations, newest first: those of one project, or (``in_project``)
        only those inside a project, or only those outside every project.
        ``before`` continues after a page's last row, by its time and id."""

        return await asyncio.to_thread(
            self._sessions_sync, limit, project_id, in_project, modes, before
        )

    async def get_session(
        self, session_id: str, *, include_deleted: bool = False
    ) -> SessionRow | None:
        return await asyncio.to_thread(
            self._get_session_sync, session_id, include_deleted
        )

    async def export_tree(
        self, session_id: str
    ) -> tuple[list[tree.TreeEntry], int | None]:
        """Every branch of a conversation, and the seq of its active leaf."""

        def read(conn: sqlite3.Connection) -> tuple[list[tree.TreeEntry], int | None]:
            return tree.all_entries(conn, session_id), tree.leaf_seq(conn, session_id)

        return await asyncio.to_thread(self._in_conn, read)

    async def import_tree(
        self,
        session_id: str,
        entries: list[tree.TreeEntry],
        active_seq: int | None,
    ) -> None:
        now = time.time()

        def write(conn: sqlite3.Connection) -> None:
            conn.execute("BEGIN IMMEDIATE")
            tree.insert_tree(
                conn,
                session_id,
                entries,
                active_seq,
                lambda sid, seq, message: self._row_values(sid, seq, message, now),
            )

        await asyncio.to_thread(self._in_conn, write)

    async def soft_delete(self, session_id: str) -> bool:
        return await asyncio.to_thread(self._soft_delete_sync, session_id)

    async def restore(self, session_id: str) -> bool:
        return await asyncio.to_thread(self._restore_sync, session_id)

    async def purge_deleted(
        self, *, grace_seconds: float = SOFT_DELETE_GRACE_SECONDS
    ) -> list[str]:
        return await asyncio.to_thread(
            self._purge_deleted_sync, time.time() - grace_seconds
        )

    # -- search, projects, attachments ---------------------------------------

    def _search_sync(
        self, text: str, limit: int, mode: str | None
    ) -> list[catalog.SearchHit]:
        with self._connect() as conn:
            return catalog.search_sync(conn, text, limit=limit, mode=mode)

    async def search(
        self, text: str, *, limit: int = 30, mode: str | None = None
    ) -> list[catalog.SearchHit]:
        return await asyncio.to_thread(
            self._search_sync, text, max(1, min(limit, 100)), mode
        )

    def _research_library_sync(
        self, words: list[str], since: float, limit: int
    ) -> list[LibraryPassage]:
        terms = [word for word in words if word.strip()][:10]
        if not terms:
            return []
        # Any of the words, best match first: a question's keywords rarely all
        # appear in one page, and BM25 ranks the pages that hold most of them.
        query = " OR ".join('"' + term.replace('"', "") + '"' for term in terms)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT s.url, s.title, s.published_at, s.retrieved_at, "
                "snippet(research_documents_fts, 0, '', '', ' … ', 48) AS passage "
                "FROM research_documents_fts f "
                "JOIN research_documents d ON d.rowid = f.rowid "
                "JOIN research_sources s ON s.id = d.source_id "
                "JOIN sessions ss ON ss.id = s.session_id "
                "WHERE research_documents_fts MATCH ? AND ss.deleted_at IS NULL "
                "AND s.retrieved_at >= ? AND s.url NOT LIKE 'attachment:%' "
                "ORDER BY rank LIMIT ?",
                (query, since, limit * 3),
            ).fetchall()
        passages: dict[str, LibraryPassage] = {}
        for row in rows:
            url = str(row["url"])
            if url in passages:
                continue
            passages[url] = LibraryPassage(
                url=url,
                title=str(row["title"] or ""),
                passage=str(row["passage"] or ""),
                published=row["published_at"],
                retrieved_at=float(row["retrieved_at"] or 0.0),
            )
        return list(passages.values())[:limit]

    async def research_library(
        self, words: list[str], *, since: float, limit: int = 6
    ) -> list[LibraryPassage]:
        """Passages from pages research read on or after ``since`` (any
        conversation still kept) that match any of ``words``."""

        try:
            return await asyncio.to_thread(
                self._research_library_sync, words, since, max(1, min(limit, 20))
            )
        except sqlite3.OperationalError:
            # A malformed match expression must not cost the run its search.
            _log.warning("Research library lookup failed", exc_info=True)
            return []

    def _in_conn(self, fn: Callable[[sqlite3.Connection], _T]) -> _T:
        with self._connect() as conn:
            return fn(conn)

    async def create_project(
        self,
        name: str,
        instructions: str = "",
        origin_mode: catalog.ProjectMode = "chat",
    ) -> catalog.ProjectRow:
        return await asyncio.to_thread(
            self._in_conn,
            lambda conn: catalog.create_project_sync(
                conn, name, instructions, origin_mode
            ),
        )

    async def projects(self, query: str | None = None) -> list[catalog.ProjectRow]:
        return await asyncio.to_thread(
            self._in_conn, lambda conn: catalog.projects_sync(conn, query)
        )

    async def project(self, project_id: str) -> catalog.ProjectRow | None:
        return await asyncio.to_thread(
            self._in_conn, lambda conn: catalog.project_sync(conn, project_id)
        )

    async def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        instructions: str | None = None,
    ) -> catalog.ProjectRow | None:
        return await asyncio.to_thread(
            self._in_conn,
            lambda conn: catalog.update_project_sync(
                conn, project_id, name=name, instructions=instructions
            ),
        )

    async def delete_project(self, project_id: str) -> bool:
        return await asyncio.to_thread(
            self._in_conn, lambda conn: catalog.delete_project_sync(conn, project_id)
        )

    async def add_attachment(self, row: catalog.AttachmentRow) -> None:
        await asyncio.to_thread(
            self._in_conn, lambda conn: catalog.add_attachment_sync(conn, row)
        )

    async def attachment(self, attachment_id: str) -> catalog.AttachmentRow | None:
        return await asyncio.to_thread(
            self._in_conn, lambda conn: catalog.attachment_sync(conn, attachment_id)
        )

    async def attachments(
        self, *, session_id: str | None = None, project_id: str | None = None
    ) -> list[catalog.AttachmentRow]:
        return await asyncio.to_thread(
            self._in_conn,
            lambda conn: catalog.attachments_sync(
                conn, session_id=session_id, project_id=project_id
            ),
        )

    async def delete_attachment(self, attachment_id: str) -> bool:
        return await asyncio.to_thread(
            self._in_conn,
            lambda conn: catalog.delete_attachment_sync(conn, attachment_id),
        )

    async def referenced_attachment_hashes(self) -> set[str]:
        return await asyncio.to_thread(self._in_conn, catalog.referenced_hashes_sync)

    def _record_model_call_sync(self, record: ModelCallRecord) -> None:
        with self._connect() as conn:
            run = conn.execute(
                "SELECT session_id FROM runs WHERE id=?", (record.run_id,)
            ).fetchone()
            if run is None or run["session_id"] != record.session_id:
                raise SessionStoreError("model call does not belong to its run/session")
            conn.execute(
                "INSERT OR IGNORE INTO model_calls(id, run_id, session_id, "
                "message_seq, started_at, payload_json) VALUES (?,?,?,?,?,?)",
                (
                    record.id,
                    record.run_id,
                    record.session_id,
                    record.message_seq,
                    record.started_at,
                    record.model_dump_json(),
                ),
            )

    async def record_model_call(self, record: ModelCallRecord) -> None:
        await asyncio.to_thread(self._record_model_call_sync, record)

    def _usage_report_sync(
        self,
        run_id: str | None,
        session_id: str | None,
        message_seq: int | None,
        limit: int,
    ) -> UsageReport:
        clauses: list[str] = []
        parameters: list[str | int] = []
        if run_id is not None:
            clauses.append("run_id=?")
            parameters.append(run_id)
        if session_id is not None:
            clauses.append("session_id=?")
            parameters.append(session_id)
        if message_seq is not None:
            clauses.append("message_seq=?")
            parameters.append(message_seq)
        if not clauses:
            raise ValueError("usage reports must be scoped")
        calls: list[ModelCallRecord] = []
        with self._connect() as conn:
            cursor = conn.execute(
                "SELECT payload_json FROM model_calls WHERE "
                + " AND ".join(clauses)
                + " ORDER BY started_at, id",
                parameters,
            )

            def records() -> Iterator[ModelCallRecord]:
                for row in cursor:
                    record = ModelCallRecord.model_validate_json(row["payload_json"])
                    if len(calls) < limit:
                        calls.append(record)
                    yield record

            totals = usage_totals(records())
        return UsageReport(
            totals=totals, calls=calls, has_more=totals.calls > len(calls)
        )

    async def usage_report(
        self,
        *,
        run_id: str | None = None,
        session_id: str | None = None,
        message_seq: int | None = None,
        limit: int = 500,
    ) -> UsageReport:
        return await asyncio.to_thread(
            self._usage_report_sync,
            run_id,
            session_id,
            message_seq,
            max(1, min(1000, limit)),
        )

    def _usage_summary_sync(
        self,
        period: UsagePeriod,
        since: float | None,
        kinds: Mapping[str, str],
    ) -> UsageSummary:
        # The mode its run had: a task's may be another by now.
        query = (
            "SELECT m.payload_json AS payload, "
            "coalesce(json_extract(r.snapshot_json, '$.mode'), "
            "json_extract(r.usage_json, '$.mode'), s.mode) AS mode "
            "FROM model_calls m JOIN sessions s ON s.id = m.session_id "
            "LEFT JOIN runs r ON r.id = m.run_id"
        )
        parameters: tuple[float, ...] = ()
        if since is not None:
            query += " WHERE m.started_at >= ?"
            parameters = (since,)
        with self._connect() as conn:
            rows = (
                (ModelCallRecord.model_validate_json(row["payload"]), str(row["mode"]))
                for row in conn.execute(query, parameters)
            )
            return summarize_usage(rows, kinds=kinds, period=period, since=since)

    async def usage_summary(
        self,
        *,
        period: UsagePeriod,
        since: float | None,
        kinds: Mapping[str, str],
    ) -> UsageSummary:
        """Calls of the conversations still kept, by the mode each ran in, local and
        API apart.

        ``kinds`` maps provider profile ids to their kind, for calls recorded
        before each call carried its own.
        """

        return await asyncio.to_thread(
            self._usage_summary_sync, period, since, dict(kinds)
        )

    async def set_title(
        self, session_id: str, title: str, *, replacing: str | None = None
    ) -> bool:
        """Name a session, and say whether it took the name. With ``replacing``,
        only while that is still its title: a name Flow made up takes seconds to
        come, and must not land on one the user has typed since."""

        return await asyncio.to_thread(
            self._set_title_sync, session_id, title, replacing
        )

    async def delete(self, session_id: str) -> None:
        await asyncio.to_thread(self._delete_sync, session_id)

    async def prune_older_than(self, cutoff: float) -> list[str]:
        return await asyncio.to_thread(self._prune_older_than_sync, cutoff)

    async def live_sessions(self, session_ids: Collection[str]) -> set[str]:
        """Those of ``session_ids`` that still exist and are not deleted."""

        if not session_ids:
            return set()
        return await asyncio.to_thread(self._live_sessions_sync, set(session_ids))

    def _live_sessions_sync(self, session_ids: set[str]) -> set[str]:
        placeholders = ", ".join("?" for _ in session_ids)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id FROM sessions WHERE deleted_at IS NULL "
                f"AND id IN ({placeholders})",
                tuple(session_ids),
            )
            return {str(row["id"]) for row in rows}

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
        snapshot: dict[str, object] | None = None,
        *,
        retain_history: bool = True,
    ) -> None:
        await asyncio.to_thread(
            self._create_run_sync,
            session_id,
            run_id,
            turn_id,
            snapshot,
            retain_history,
        )

    async def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        outcome: str | None = None,
        error_code: str | None = None,
        usage: dict[str, object] | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._finish_run_sync,
            run_id,
            status,
            outcome,
            error_code,
            usage,
        )

    async def scrub_run_content(self, run_id: str) -> None:
        await asyncio.to_thread(self._scrub_run_content_sync, run_id)

    async def interrupt_incomplete_runs(self) -> int:
        return await asyncio.to_thread(self._interrupt_incomplete_runs_sync)

    async def prune_empty_sessions(self, *, older_than_seconds: float = 3_600) -> int:
        return await asyncio.to_thread(
            self._prune_empty_sessions_sync, older_than_seconds
        )

    async def run_ids(self) -> set[str]:
        """Every run whose task still exists, a deleted one that can be undone
        included: whatever is kept beside the database belongs to one of these."""

        return await asyncio.to_thread(self._run_ids_sync)

    def _run_ids_sync(self) -> set[str]:
        with self._connect() as conn:
            return {str(row["id"]) for row in conn.execute("SELECT id FROM runs")}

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

    async def prune_run_events(self, *, limit: int = 100) -> int:
        return await asyncio.to_thread(self._prune_run_events_sync, limit)

    async def has_run_event(self, run_id: str, event_type: str) -> bool:
        return await asyncio.to_thread(self._has_run_event_sync, run_id, event_type)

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
        publisher: str | None = None,
        author: str | None = None,
        published_at: str | None = None,
        normalized_url: str | None = None,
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
            publisher,
            author,
            published_at,
            normalized_url,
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

    # -- document library --------------------------------------------------

    async def add_document(
        self,
        *,
        title: str,
        source: str,
        media_type: str = "text/plain",
        byte_size: int = 0,
    ) -> DocumentRow:
        return await asyncio.to_thread(
            self._add_document_sync, title, source, media_type, byte_size
        )

    async def document(self, document_id: str) -> DocumentRow | None:
        return await asyncio.to_thread(self._document_sync, document_id)

    async def documents(self, limit: int = 200) -> list[DocumentRow]:
        return await asyncio.to_thread(self._documents_sync, limit)

    async def replace_document_chunks(self, document_id: str, chunks: list[str]) -> int:
        """Swap in a new chunk set atomically.

        Replace, never append: a re-index of an edited document must not leave
        the previous text retrievable, or a question can be answered from a
        version of the document that no longer exists.
        """

        return await asyncio.to_thread(
            self._replace_document_chunks_sync, document_id, chunks
        )

    async def document_chunks(self, document_id: str) -> list[DocumentChunkRow]:
        return await asyncio.to_thread(self._document_chunks_sync, document_id)

    async def set_document_status(
        self, document_id: str, status: str, *, error: str | None = None
    ) -> None:
        await asyncio.to_thread(
            self._set_document_status_sync, document_id, status, error
        )

    async def delete_document(self, document_id: str) -> bool:
        return await asyncio.to_thread(self._delete_document_sync, document_id)

    async def document_statuses(self, document_ids: list[str]) -> dict[str, str]:
        """``{id: status}`` for the ids that exist; missing ids are absent."""

        if not document_ids:
            return {}
        return await asyncio.to_thread(self._document_statuses_sync, list(document_ids))

    async def interrupt_incomplete_documents(self) -> int:
        return await asyncio.to_thread(self._interrupt_incomplete_documents_sync)

    def _document_statuses_sync(self, document_ids: list[str]) -> dict[str, str]:
        unique = list(dict.fromkeys(document_ids))
        placeholders = ", ".join("?" for _ in unique)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT id, status FROM documents WHERE id IN ({placeholders})",
                unique,
            ).fetchall()
        return {row["id"]: row["status"] for row in rows}

    def _interrupt_incomplete_documents_sync(self) -> int:
        """Fail documents whose indexing lost its process, as runs are failed.

        Indexing runs inside the backend. After a crash or an app close part-way
        through, nothing will ever finish the job, and a row left ``pending`` or
        ``indexing`` would show a spinner forever. The uploaded bytes are not
        kept, so the user has to give the file again; the reason says so.
        """

        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE documents SET status = 'failed', error = ?, updated_at = ? "
                "WHERE status IN ('pending', 'indexing')",
                (
                    "Indexing stopped when Flow closed before it finished. "
                    "Reindex the file to finish adding it.",
                    time.time(),
                ),
            )
            return cursor.rowcount

    def _add_document_sync(
        self, title: str, source: str, media_type: str, byte_size: int
    ) -> DocumentRow:
        now = time.time()
        document_id = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO documents(
                    id, title, source, media_type, byte_size,
                    status, error, chunk_count, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 'pending', NULL, 0, ?, ?)
                """,
                (document_id, title, source, media_type, int(byte_size), now, now),
            )
        row = self._document_sync(document_id)
        assert row is not None
        return row

    def _document_sync(self, document_id: str) -> DocumentRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM documents WHERE id = ?", (document_id,)
            ).fetchone()
        return _document_row(row) if row is not None else None

    def _documents_sync(self, limit: int) -> list[DocumentRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM documents ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (max(1, int(limit)),),
            ).fetchall()
        return [_document_row(row) for row in rows]

    def _replace_document_chunks_sync(self, document_id: str, chunks: list[str]) -> int:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM document_chunks WHERE document_id = ?", (document_id,)
            )
            conn.executemany(
                (
                    "INSERT INTO document_chunks(id, "
                    "document_id, ordinal, text) VALUES (?, "
                    "?, ?, ?)"
                ),
                [
                    (uuid.uuid4().hex, document_id, ordinal, text)
                    for ordinal, text in enumerate(chunks)
                ],
            )
            conn.execute(
                "UPDATE documents SET chunk_count = ?, updated_at = ? WHERE id = ?",
                (len(chunks), now, document_id),
            )
        return len(chunks)

    def _document_chunks_sync(self, document_id: str) -> list[DocumentChunkRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM document_chunks WHERE document_id = ? ORDER BY ordinal",
                (document_id,),
            ).fetchall()
        return [
            DocumentChunkRow(
                id=row["id"],
                document_id=row["document_id"],
                ordinal=int(row["ordinal"]),
                text=row["text"],
            )
            for row in rows
        ]

    def _set_document_status_sync(
        self, document_id: str, status: str, error: str | None
    ) -> None:
        with self._connect() as conn:
            conn.execute(
                (
                    "UPDATE documents SET status = ?, error "
                    "= ?, updated_at = ? WHERE id = ?"
                ),
                # The reason is cleared with the state: a document that indexed
                # successfully must not keep displaying why it failed last time.
                (status, error, time.time(), document_id),
            )

    def _delete_document_sync(self, document_id: str) -> bool:
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
            return cursor.rowcount > 0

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
        claim: str | None = None,
        locator: str | None = None,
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
            claim,
            locator,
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
        return await asyncio.to_thread(
            self._research_notes_sync, session_id, limit, question
        )

    async def delete_research_note(self, note_id: str) -> bool:
        return await asyncio.to_thread(self._delete_research_note_sync, note_id)

    # -- research run state (resume) ------------------------------------------

    def _save_research_run_sync(
        self,
        run_id: str,
        session_id: str,
        stage: str,
        state: dict[str, Any],
        basis: str | None,
        preset: str | None,
    ) -> None:
        now = time.time()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO research_runs (run_id, session_id, stage, state_json, "
                "basis, preset, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?) "
                "ON CONFLICT(run_id) DO UPDATE SET stage=excluded.stage, "
                "state_json=excluded.state_json, basis=excluded.basis, "
                "preset=excluded.preset, updated_at=excluded.updated_at",
                (
                    run_id,
                    session_id,
                    stage,
                    json.dumps(state, separators=(",", ":"), default=str),
                    basis,
                    preset,
                    now,
                    now,
                ),
            )

    @staticmethod
    def _to_research_run_row(row: sqlite3.Row) -> ResearchRunStateRow:
        try:
            state = json.loads(row["state_json"])
        except (json.JSONDecodeError, TypeError):
            state = {}
        return ResearchRunStateRow(
            run_id=row["run_id"],
            session_id=row["session_id"],
            stage=row["stage"],
            state=state if isinstance(state, dict) else {},
            basis=row["basis"],
            preset=row["preset"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    def _research_run_sync(self, run_id: str) -> ResearchRunStateRow | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM research_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        return None if row is None else self._to_research_run_row(row)

    def _research_runs_sync(
        self, session_id: str, limit: int
    ) -> list[ResearchRunStateRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_runs WHERE session_id=? "
                "ORDER BY updated_at DESC LIMIT ?",
                (session_id, max(1, min(limit, 100))),
            ).fetchall()
        return [self._to_research_run_row(row) for row in rows]

    async def save_research_run(
        self,
        run_id: str,
        session_id: str,
        *,
        stage: str,
        state: dict[str, Any],
        basis: str | None = None,
        preset: str | None = None,
    ) -> None:
        await asyncio.to_thread(
            self._save_research_run_sync,
            run_id,
            session_id,
            stage,
            state,
            basis,
            preset,
        )

    async def research_run(self, run_id: str) -> ResearchRunStateRow | None:
        return await asyncio.to_thread(self._research_run_sync, run_id)

    async def research_runs(
        self, session_id: str, limit: int = 10
    ) -> list[ResearchRunStateRow]:
        return await asyncio.to_thread(self._research_runs_sync, session_id, limit)

    def _delivered_research_runs_sync(self, limit: int) -> list[ResearchRunStateRow]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM research_runs WHERE stage='delivered' "
                "ORDER BY updated_at DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
        return [self._to_research_run_row(row) for row in rows]

    async def delivered_research_runs(
        self, limit: int = 20
    ) -> list[ResearchRunStateRow]:
        """The latest delivered runs of every conversation, newest first."""

        return await asyncio.to_thread(self._delivered_research_runs_sync, limit)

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
