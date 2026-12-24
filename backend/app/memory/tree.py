"""Conversation branches: every message has a parent, the session an active leaf.

Editing a prompt or regenerating an answer never rewrites history. The new
prompt is stored as a *sibling* of the one it replaces (same parent), and the
session's ``active_leaf_id`` moves to the end of the new branch. What the model
sees, and what the transcript shows, is the path from that leaf back to the
root; the other branches stay in the table and can be selected again.

Rows written before schema 12 were back-filled as one chain in ``seq`` order,
so an old conversation is simply a tree with no branches.

All functions take an open connection: the caller owns the transaction.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass

from ..agent.content import parts_from_json
from ..agent.events import ChatMessage, ToolCall


class BranchError(ValueError):
    """The requested message does not exist in this conversation."""


@dataclass(frozen=True)
class PathEntry:
    """One message on the active path, with where it sits among its siblings."""

    message: ChatMessage
    id: int
    seq: int
    #: 0-based position among messages that share this one's parent.
    branch_index: int
    branch_count: int
    reasoning: str | None = None
    #: Seqs of every message sharing this one's parent, oldest first.
    sibling_seqs: tuple[int, ...] = ()
    #: The run that wrote this message (None for rows from before schema 12).
    run_id: str | None = None


_COLUMNS = (
    "id, parent_id, seq, role, content, content_parts, tool_calls, tool_call_id, "
    "name, incomplete, error_code, reasoning, run_id"
)


def _message(row: sqlite3.Row) -> ChatMessage:
    return ChatMessage(
        role=row["role"],
        content=parts_from_json(row["content_parts"])
        if row["content_parts"] is not None
        else row["content"],
        tool_calls=[ToolCall(**call) for call in json.loads(row["tool_calls"])]
        if row["tool_calls"]
        else [],
        tool_call_id=row["tool_call_id"],
        name=row["name"],
        incomplete=bool(row["incomplete"]),
        error_code=row["error_code"],
    )


def active_leaf(conn: sqlite3.Connection, session_id: str) -> int | None:
    row = conn.execute(
        "SELECT active_leaf_id FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    return None if row is None or row[0] is None else int(row[0])


def set_active_leaf(
    conn: sqlite3.Connection, session_id: str, leaf_id: int | None
) -> None:
    conn.execute(
        "UPDATE sessions SET active_leaf_id = ? WHERE id = ?", (leaf_id, session_id)
    )


def active_path(conn: sqlite3.Connection, session_id: str) -> list[PathEntry]:
    """The conversation as the model and the reader see it, oldest first."""

    rows = {
        int(row["id"]): row
        for row in conn.execute(
            f"SELECT {_COLUMNS} FROM messages WHERE session_id = ?", (session_id,)
        )
    }
    if not rows:
        return []
    children: dict[int | None, list[int]] = {}
    for message_id, row in rows.items():
        parent = row["parent_id"]
        children.setdefault(None if parent is None else int(parent), []).append(
            message_id
        )
    for siblings in children.values():
        siblings.sort()

    path: list[int] = []
    seen: set[int] = set()
    cursor = active_leaf(conn, session_id)
    # A cycle can only come from a corrupted file; stop rather than spin.
    while cursor is not None and cursor in rows and cursor not in seen:
        seen.add(cursor)
        path.append(cursor)
        parent = rows[cursor]["parent_id"]
        cursor = None if parent is None else int(parent)
    path.reverse()

    entries: list[PathEntry] = []
    for message_id in path:
        row = rows[message_id]
        parent = row["parent_id"]
        siblings = children.get(None if parent is None else int(parent), [message_id])
        entries.append(
            PathEntry(
                message=_message(row),
                id=message_id,
                seq=int(row["seq"]),
                branch_index=siblings.index(message_id),
                branch_count=len(siblings),
                reasoning=row["reasoning"],
                sibling_seqs=tuple(int(rows[item]["seq"]) for item in siblings)
                if len(siblings) > 1
                else (),
                run_id=row["run_id"],
            )
        )
    return entries


def _message_id(conn: sqlite3.Connection, session_id: str, seq: int) -> sqlite3.Row:
    row: sqlite3.Row | None = conn.execute(
        "SELECT id, parent_id, role FROM messages WHERE session_id = ? AND seq = ?",
        (session_id, seq),
    ).fetchone()
    if row is None:
        raise BranchError("That message is no longer here. Open the task again.")
    return row


def begin_branch(conn: sqlite3.Connection, session_id: str, seq: int) -> None:
    """Make the next appended message a sibling of the user message ``seq``.

    Only prompts branch: an answer is regenerated by re-sending its prompt, so
    every branch point is a user message and its siblings are alternative
    prompts (edited, or the same text asked again).
    """

    row = _message_id(conn, session_id, seq)
    if row["role"] != "user":
        raise BranchError("Only one of your own messages can be edited or sent again.")
    parent = row["parent_id"]
    set_active_leaf(conn, session_id, None if parent is None else int(parent))


def select_branch(conn: sqlite3.Connection, session_id: str, seq: int) -> None:
    """Show the branch that runs through message ``seq``.

    The leaf is that branch's most recent continuation: from ``seq`` follow
    the newest child at every step, which is where the reader last left it in
    the common case of editing and moving on.
    """

    cursor = int(_message_id(conn, session_id, seq)["id"])
    seen = {cursor}
    while True:
        child = conn.execute(
            "SELECT id FROM messages WHERE session_id = ? AND parent_id = ? "
            "ORDER BY id DESC LIMIT 1",
            (session_id, cursor),
        ).fetchone()
        if child is None or int(child["id"]) in seen:
            break
        cursor = int(child["id"])
        seen.add(cursor)
    set_active_leaf(conn, session_id, cursor)


@dataclass(frozen=True)
class TreeEntry:
    """One stored message in any branch, for export."""

    message: ChatMessage
    seq: int
    parent_seq: int | None
    reasoning: str | None


def all_entries(conn: sqlite3.Connection, session_id: str) -> list[TreeEntry]:
    rows = conn.execute(
        f"SELECT {_COLUMNS} FROM messages WHERE session_id = ? ORDER BY seq",
        (session_id,),
    ).fetchall()
    seq_by_id = {int(row["id"]): int(row["seq"]) for row in rows}
    return [
        TreeEntry(
            message=_message(row),
            seq=int(row["seq"]),
            parent_seq=None
            if row["parent_id"] is None
            else seq_by_id.get(int(row["parent_id"])),
            reasoning=row["reasoning"],
        )
        for row in rows
    ]


def leaf_seq(conn: sqlite3.Connection, session_id: str) -> int | None:
    row = conn.execute(
        "SELECT m.seq FROM sessions s JOIN messages m ON m.id = s.active_leaf_id "
        "WHERE s.id = ?",
        (session_id,),
    ).fetchone()
    return None if row is None else int(row[0])


def insert_tree(
    conn: sqlite3.Connection,
    session_id: str,
    entries: list[TreeEntry],
    active_seq: int | None,
    row_values: Callable[[str, int, ChatMessage], tuple[object, ...]],
) -> None:
    """Write an imported tree with fresh ids, keeping every parent link.

    ``entries`` must list each parent before its children (export order does).
    """

    new_ids: dict[int, int] = {}
    for index, entry in enumerate(entries):
        parent = None if entry.parent_seq is None else new_ids.get(entry.parent_seq)
        if entry.parent_seq is not None and parent is None:
            raise BranchError(f"message {entry.seq} refers to a missing parent")
        entry.message.display_reasoning = entry.reasoning
        cursor = conn.execute(
            "INSERT INTO messages "
            "(session_id, seq, role, content, tool_calls, tool_call_id, name, "
            "created_at, content_parts, incomplete, error_code, reasoning, parent_id) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (*row_values(session_id, index, entry.message), parent),
        )
        assert cursor.lastrowid is not None
        new_ids[entry.seq] = cursor.lastrowid
    leaf = new_ids.get(active_seq) if active_seq is not None else None
    if leaf is None and new_ids:
        leaf = max(new_ids.values())
    set_active_leaf(conn, session_id, leaf)


def backfill(conn: sqlite3.Connection) -> None:
    """Link pre-tree rows into one chain per session, in ``seq`` order."""

    conn.execute(
        "UPDATE messages SET parent_id = ("
        "SELECT prior.id FROM messages AS prior "
        "WHERE prior.session_id = messages.session_id AND prior.seq < messages.seq "
        "ORDER BY prior.seq DESC LIMIT 1) "
        "WHERE parent_id IS NULL"
    )
    conn.execute(
        "UPDATE sessions SET active_leaf_id = ("
        "SELECT id FROM messages WHERE session_id = sessions.id "
        "ORDER BY seq DESC LIMIT 1) "
        "WHERE active_leaf_id IS NULL"
    )
