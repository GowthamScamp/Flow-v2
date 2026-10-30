"""Finding, grouping and attaching: full-text search, projects and attachments.

Search is SQLite FTS5 over conversation titles and the text of prompts and
answers. Tool output is deliberately left out: it is large, mostly file
contents, and would drown the conversations people are actually looking for.
Both indexes are maintained by triggers, so no write path can forget them.

All ``*_sync`` helpers take an open connection; the caller owns the transaction.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

SEARCH_SCHEMA = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(
    content, content='messages', content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS messages_fts_insert AFTER INSERT ON messages
WHEN new.role IN ('user', 'assistant') AND new.content IS NOT NULL
BEGIN
    INSERT INTO messages_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS messages_fts_delete AFTER DELETE ON messages
WHEN old.role IN ('user', 'assistant') AND old.content IS NOT NULL
BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, content)
    VALUES ('delete', old.id, old.content);
END;
CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5(
    title, session_id UNINDEXED,
    tokenize='unicode61 remove_diacritics 2'
);
CREATE TRIGGER IF NOT EXISTS titles_fts_insert AFTER INSERT ON sessions
BEGIN
    INSERT INTO titles_fts(title, session_id) VALUES (new.title, new.id);
END;
CREATE TRIGGER IF NOT EXISTS titles_fts_update AFTER UPDATE OF title ON sessions
BEGIN
    DELETE FROM titles_fts WHERE session_id = old.id;
    INSERT INTO titles_fts(title, session_id) VALUES (new.title, new.id);
END;
CREATE TRIGGER IF NOT EXISTS titles_fts_delete AFTER DELETE ON sessions
BEGIN
    DELETE FROM titles_fts WHERE session_id = old.id;
END;
"""

CATALOG_SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attachments (
    id          TEXT PRIMARY KEY,
    session_id  TEXT REFERENCES sessions(id) ON DELETE CASCADE,
    project_id  TEXT REFERENCES projects(id) ON DELETE CASCADE,
    filename    TEXT NOT NULL,
    media_type  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    byte_size   INTEGER NOT NULL,
    sha256      TEXT NOT NULL,
    meta_json   TEXT NOT NULL DEFAULT '{}',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attachments_session ON attachments(session_id);
CREATE INDEX IF NOT EXISTS idx_attachments_project ON attachments(project_id);
CREATE INDEX IF NOT EXISTS idx_attachments_sha ON attachments(sha256);
"""


def backfill_search(conn: sqlite3.Connection) -> None:
    conn.execute(
        "INSERT INTO messages_fts(rowid, content) SELECT id, content FROM messages "
        "WHERE role IN ('user', 'assistant') AND content IS NOT NULL"
    )
    conn.execute(
        "INSERT INTO titles_fts(title, session_id) SELECT title, id FROM sessions"
    )


# -- search ------------------------------------------------------------------


@dataclass
class SearchHit:
    session_id: str
    title: str
    mode: str
    updated_at: float
    #: Matched text with the hits wrapped in U+E000/U+E001 (never real markup).
    snippet: str
    #: The matching message, or None when only the title matched.
    message_seq: int | None = None
    pinned: bool = False
    #: The project the conversation belongs to, if any.
    project_id: str | None = None


MARK_START = ""
MARK_END = ""
_TOKEN = re.compile(r"[\w]+", re.UNICODE)


def fts_query(text: str) -> str | None:
    """A safe FTS5 query: every word must appear, the last may be a prefix.

    User input is never passed through as FTS syntax, so quotes, ``NEAR`` or a
    stray ``*`` cannot produce a syntax error or an unexpected match.
    """

    words = _TOKEN.findall(text)[:12]
    if not words:
        return None
    quoted = [f'"{word}"' for word in words]
    quoted[-1] += "*"
    return " ".join(quoted)


def search_sync(
    conn: sqlite3.Connection, text: str, *, limit: int, mode: str | None
) -> list[SearchHit]:
    query = fts_query(text)
    if query is None:
        return []
    mode_clause = " AND s.mode = ?" if mode else ""
    mode_args: tuple[str, ...] = (mode,) if mode else ()
    hits: dict[str, SearchHit] = {}
    for row in conn.execute(
        "SELECT s.id, s.title, s.mode, s.updated_at, s.pinned_at, s.project_id, "
        f"snippet(titles_fts, 0, '{MARK_START}', '{MARK_END}', '…', 12) AS snip "
        "FROM titles_fts JOIN sessions s ON s.id = titles_fts.session_id "
        f"WHERE titles_fts MATCH ? AND s.deleted_at IS NULL{mode_clause} "
        "ORDER BY rank LIMIT ?",
        (query, *mode_args, limit),
    ):
        hits[row["id"]] = SearchHit(
            session_id=row["id"],
            title=row["title"],
            mode=row["mode"],
            updated_at=float(row["updated_at"]),
            snippet=row["snip"],
            pinned=row["pinned_at"] is not None,
            project_id=row["project_id"],
        )
    for row in conn.execute(
        "SELECT s.id, s.title, s.mode, s.updated_at, s.pinned_at, s.project_id, m.seq, "
        f"snippet(messages_fts, 0, '{MARK_START}', '{MARK_END}', '…', 16) AS snip "
        "FROM messages_fts JOIN messages m ON m.id = messages_fts.rowid "
        "JOIN sessions s ON s.id = m.session_id "
        f"WHERE messages_fts MATCH ? AND s.deleted_at IS NULL{mode_clause} "
        "ORDER BY rank LIMIT ?",
        (query, *mode_args, limit * 4),
    ):
        # One hit per conversation: its title match, else its best message.
        if row["id"] in hits:
            continue
        hits[row["id"]] = SearchHit(
            session_id=row["id"],
            title=row["title"],
            mode=row["mode"],
            updated_at=float(row["updated_at"]),
            snippet=row["snip"],
            message_seq=int(row["seq"]),
            pinned=row["pinned_at"] is not None,
            project_id=row["project_id"],
        )
        if len(hits) >= limit:
            break
    return list(hits.values())[:limit]


# -- projects ----------------------------------------------------------------


#: The mode a project was created in; its conversations may be of any mode.
ProjectMode = Literal["chat", "research", "coding"]
PROJECT_MODES: tuple[ProjectMode, ...] = ("chat", "research", "coding")


@dataclass
class ProjectRow:
    id: str
    name: str
    instructions: str
    created_at: float
    updated_at: float
    session_count: int = 0
    origin_mode: ProjectMode = "chat"


def _project(row: sqlite3.Row) -> ProjectRow:
    origin = str(row["origin_mode"])
    return ProjectRow(
        id=row["id"],
        name=row["name"],
        instructions=row["instructions"],
        created_at=float(row["created_at"]),
        updated_at=float(row["updated_at"]),
        session_count=int(row["n"]),
        origin_mode=next((mode for mode in PROJECT_MODES if mode == origin), "chat"),
    )


_PROJECT_SELECT = (
    "SELECT p.*, (SELECT COUNT(*) FROM sessions s WHERE s.project_id = p.id "
    "AND s.deleted_at IS NULL) AS n FROM projects p"
)


def create_project_sync(
    conn: sqlite3.Connection,
    name: str,
    instructions: str,
    origin_mode: ProjectMode = "chat",
) -> ProjectRow:
    project_id = uuid.uuid4().hex
    now = time.time()
    conn.execute(
        "INSERT INTO projects(id, name, instructions, created_at, updated_at, "
        "origin_mode) VALUES (?,?,?,?,?,?)",
        (project_id, name, instructions, now, now, origin_mode),
    )
    row = conn.execute(f"{_PROJECT_SELECT} WHERE p.id = ?", (project_id,)).fetchone()
    return _project(row)


def _like(text: str) -> str:
    """``text`` as a LIKE pattern (escape ``!``) that matches it literally,
    anywhere: a typed % or _ is a character, not a wildcard."""

    escaped = text.replace("!", "!!").replace("%", "!%").replace("_", "!_")
    return f"%{escaped}%"


def projects_sync(
    conn: sqlite3.Connection, query: str | None = None
) -> list[ProjectRow]:
    """Projects, most recently changed first; with ``query``, those whose
    name or instructions contain it (case-insensitive for ASCII)."""

    text = " ".join((query or "").split())
    if not text:
        rows = conn.execute(f"{_PROJECT_SELECT} ORDER BY p.updated_at DESC")
    else:
        pattern = _like(text)
        rows = conn.execute(
            f"{_PROJECT_SELECT} WHERE p.name LIKE ? ESCAPE '!' "
            "OR p.instructions LIKE ? ESCAPE '!' "
            "ORDER BY (p.name LIKE ? ESCAPE '!') DESC, p.updated_at DESC",
            (pattern, pattern, pattern),
        )
    return [_project(row) for row in rows]


def project_sync(conn: sqlite3.Connection, project_id: str) -> ProjectRow | None:
    row = conn.execute(f"{_PROJECT_SELECT} WHERE p.id = ?", (project_id,)).fetchone()
    return None if row is None else _project(row)


def update_project_sync(
    conn: sqlite3.Connection,
    project_id: str,
    *,
    name: str | None,
    instructions: str | None,
) -> ProjectRow | None:
    current = project_sync(conn, project_id)
    if current is None:
        return None
    conn.execute(
        "UPDATE projects SET name = ?, instructions = ?, updated_at = ? WHERE id = ?",
        (
            current.name if name is None else name,
            current.instructions if instructions is None else instructions,
            time.time(),
            project_id,
        ),
    )
    return project_sync(conn, project_id)


def delete_project_sync(conn: sqlite3.Connection, project_id: str) -> bool:
    """Delete a project; its conversations stay, ungrouped."""

    conn.execute(
        "UPDATE sessions SET project_id = NULL WHERE project_id = ?", (project_id,)
    )
    return conn.execute("DELETE FROM projects WHERE id = ?", (project_id,)).rowcount > 0


# -- attachments -------------------------------------------------------------


@dataclass
class AttachmentRow:
    id: str
    session_id: str | None
    project_id: str | None
    filename: str
    media_type: str
    kind: str
    byte_size: int
    sha256: str
    created_at: float
    meta: dict[str, Any] = field(default_factory=dict)


def _attachment(row: sqlite3.Row) -> AttachmentRow:
    try:
        meta = json.loads(row["meta_json"] or "{}")
    except json.JSONDecodeError:
        meta = {}
    return AttachmentRow(
        id=row["id"],
        session_id=row["session_id"],
        project_id=row["project_id"],
        filename=row["filename"],
        media_type=row["media_type"],
        kind=row["kind"],
        byte_size=int(row["byte_size"]),
        sha256=row["sha256"],
        created_at=float(row["created_at"]),
        meta=meta if isinstance(meta, dict) else {},
    )


def add_attachment_sync(conn: sqlite3.Connection, row: AttachmentRow) -> None:
    conn.execute(
        "INSERT INTO attachments(id, session_id, project_id, filename, media_type, "
        "kind, byte_size, sha256, meta_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (
            row.id,
            row.session_id,
            row.project_id,
            row.filename,
            row.media_type,
            row.kind,
            row.byte_size,
            row.sha256,
            json.dumps(row.meta),
            row.created_at,
        ),
    )


def attachment_sync(
    conn: sqlite3.Connection, attachment_id: str
) -> AttachmentRow | None:
    row = conn.execute(
        "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
    ).fetchone()
    return None if row is None else _attachment(row)


def attachments_sync(
    conn: sqlite3.Connection,
    *,
    session_id: str | None = None,
    project_id: str | None = None,
) -> list[AttachmentRow]:
    if session_id is not None:
        rows = conn.execute(
            "SELECT * FROM attachments WHERE session_id = ? ORDER BY created_at",
            (session_id,),
        )
    elif project_id is not None:
        rows = conn.execute(
            "SELECT * FROM attachments WHERE project_id = ? ORDER BY created_at",
            (project_id,),
        )
    else:
        return []
    return [_attachment(row) for row in rows]


def delete_attachment_sync(conn: sqlite3.Connection, attachment_id: str) -> bool:
    return (
        conn.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,)).rowcount
        > 0
    )


def referenced_hashes_sync(conn: sqlite3.Connection) -> set[str]:
    """Content hashes still referenced by a row; anything else on disk is garbage."""

    return {
        str(row[0]) for row in conn.execute("SELECT DISTINCT sha256 FROM attachments")
    }
