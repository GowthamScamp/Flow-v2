"""SQLite upgrade helpers shared by transcript and settings persistence."""

from __future__ import annotations

import os
import sqlite3
import tempfile
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from .file_security import ensure_private_directory, ensure_private_file


def execute_statements(conn: sqlite3.Connection, script: str) -> None:
    """Execute a script without executescript's implicit transaction commit.

    SQLite's parser recognizes quoted semicolons and trigger bodies. Keeping
    transaction ownership with the caller makes DDL and migration stamps roll
    back together if any step fails.
    """
    pending = ""
    for character in script:
        pending += character
        if character == ";" and sqlite3.complete_statement(pending):
            conn.execute(pending)
            pending = ""
    if pending.strip():
        conn.execute(pending)


def backup_before_upgrade(
    conn: sqlite3.Connection, path: Path, version: int
) -> Path | None:
    """Publish a consistent pre-upgrade copy, retaining five per database.

    Call before beginning the migration transaction. The backup API includes
    committed WAL data; an ordinary copy of the .db file does not. An empty
    initial database has no user state to recover and needs no backup.
    Failures propagate so upgrades cannot proceed without their recovery copy.
    """
    if conn.in_transaction:
        raise RuntimeError("database backup must precede the migration transaction")
    if (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE "
            "type='table' AND name NOT LIKE "
            "'sqlite_%' LIMIT 1"
        ).fetchone()
        is None
    ):
        return None
    directory = ensure_private_directory(path.parent / "backups")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    destination = (
        directory / f"{path.stem}-v{version}-{stamp}-{uuid.uuid4().hex[:8]}.db"
    )
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=".migration-", suffix=".tmp", dir=directory
    )
    os.close(descriptor)
    temporary = ensure_private_file(temporary_name)
    try:
        with closing(sqlite3.connect(temporary)) as backup:
            conn.backup(backup, pages=256, sleep=0.01)
            if backup.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("migration backup integrity check failed")
        os.replace(temporary, destination)
        ensure_private_file(destination)
    finally:
        temporary.unlink(missing_ok=True)
    copies = sorted(
        directory.glob(f"{path.stem}-v*-*.db"),
        key=lambda item: item.stat().st_mtime_ns,
        reverse=True,
    )
    for old in copies[5:]:
        old.unlink()
    return destination
