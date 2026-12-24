"""Upgrades preserve an independently readable, pre-migration recovery copy."""

from __future__ import annotations

import sqlite3
from contextlib import closing

import pytest

from app.memory.db import _SCHEMA, _SCHEMA_VERSION, SessionStore, SessionStoreError
from app.settings.store import SettingsStore, SettingsStoreError


def legacy_transcript(path):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(_SCHEMA)
        conn.execute("INSERT INTO schema_meta VALUES ('schema_version', '7')")
        conn.execute(
            "INSERT INTO sessions(id, mode, title, "
            "created_at, updated_at) VALUES ('kept', "
            "'chat', 'Old title', 1, 1)"
        )
        conn.execute(
            "INSERT INTO messages(id, session_id, "
            "seq, role, content, created_at) VALUES "
            "(42, 'kept', 0, 'user', 'Keep my "
            "history', 1)"
        )


def test_v7_upgrade_backs_up_once_and_preserves_ids(tmp_path):
    path = tmp_path / "code_chat.db"
    legacy_transcript(path)
    SessionStore(path)
    backups = list((tmp_path / "backups").glob("code_chat-v7-*.db"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as conn:
        assert (
            conn.execute(
                "SELECT value FROM schema_meta WHERE key='schema_version'"
            ).fetchone()[0]
            == "7"
        )
        assert conn.execute("SELECT id, content FROM messages").fetchone() == (
            42,
            "Keep my history",
        )
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute(
            "SELECT version FROM session_migrations ORDER BY version"
        ).fetchall() == [(version,) for version in range(7, _SCHEMA_VERSION + 1)]
        assert conn.execute("SELECT id, content FROM messages").fetchone() == (
            42,
            "Keep my history",
        )
    SessionStore(path)
    assert list((tmp_path / "backups").glob("*.db")) == backups


def test_new_databases_do_not_create_empty_backups(tmp_path):
    SessionStore(tmp_path / "code_chat.db")
    SettingsStore(tmp_path / "settings.db")
    assert not list((tmp_path / "backups").glob("*.db"))


def test_settings_upgrade_backup_preserves_wal_data(tmp_path):
    path = tmp_path / "settings.db"
    SettingsStore(path)
    # Keep a live WAL connection: copying only the main file would lose this write.
    with closing(sqlite3.connect(path)) as source, source:
        source.execute("PRAGMA user_version = 9")
        source.execute("UPDATE app_settings SET updated_at='kept-in-wal'")
        source.commit()
        SettingsStore(path)
        backups = list((tmp_path / "backups").glob("settings-v9-*.db"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as backup:
            assert backup.execute("PRAGMA user_version").fetchone()[0] == 9
            assert (
                backup.execute("SELECT updated_at FROM app_settings").fetchone()[0]
                == "kept-in-wal"
            )
    SettingsStore(path)
    assert list((tmp_path / "backups").glob("*.db")) == backups


def test_backup_rotation_keeps_latest_five_per_database(tmp_path):
    path = tmp_path / "settings.db"
    SettingsStore(path)
    made: list[str] = []
    for _ in range(7):
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("PRAGMA user_version = 9")
        SettingsStore(path)
        now = {item.name for item in (tmp_path / "backups").glob("settings-v9-*.db")}
        [newest] = now - set(made)
        made.append(newest)
    assert sorted(now) == sorted(made[-5:]), "the newest five, not any five"


@pytest.mark.parametrize("kind", ["transcript", "settings"])
def test_newer_schema_is_refused_without_backup_or_stamp_changes(tmp_path, kind):
    path = tmp_path / f"{kind}.db"
    if kind == "transcript":
        legacy_transcript(path)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("UPDATE schema_meta SET value='999'")
        constructor, error = SessionStore, SessionStoreError
    else:
        SettingsStore(path)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("PRAGMA user_version = 999")
        constructor, error = SettingsStore, SettingsStoreError
    with pytest.raises(error, match="newer"):
        constructor(path)
    assert not list((tmp_path / "backups").glob("*.db"))


def test_failed_transcript_migration_rolls_back_and_keeps_backup(tmp_path, monkeypatch):
    path = tmp_path / "code_chat.db"
    legacy_transcript(path)

    def fail(conn):
        conn.execute("CREATE TABLE should_not_survive (id INTEGER)")
        raise sqlite3.OperationalError("migration interrupted")

    monkeypatch.setattr(SessionStore, "_migrate_to_8", staticmethod(fail))
    with pytest.raises(sqlite3.OperationalError, match="interrupted"):
        SessionStore(path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("SELECT value FROM schema_meta").fetchone()[0] == "7"
        assert (
            conn.execute(
                "SELECT name FROM sqlite_master WHERE name='should_not_survive'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute("SELECT content FROM messages WHERE id=42").fetchone()[0]
            == "Keep my history"
        )
    assert len(list((tmp_path / "backups").glob("code_chat-v7-*.db"))) == 1


@pytest.mark.parametrize("kind", ["transcript", "settings"])
def test_upgrade_aborts_if_backup_cannot_be_created(tmp_path, monkeypatch, kind):
    path = tmp_path / f"{kind}.db"
    if kind == "transcript":
        legacy_transcript(path)
        module, constructor = "app.memory.db", SessionStore
    else:
        SettingsStore(path)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute("PRAGMA user_version = 9")
        module, constructor = "app.settings.store", SettingsStore

    def fail_backup(*_args):
        raise OSError("backup disk is full")

    monkeypatch.setattr(f"{module}.backup_before_upgrade", fail_backup)
    with pytest.raises(OSError, match="disk is full"):
        constructor(path)
    with closing(sqlite3.connect(path)) as conn:
        if kind == "transcript":
            assert conn.execute("SELECT value FROM schema_meta").fetchone()[0] == "7"
        else:
            assert conn.execute("PRAGMA user_version").fetchone()[0] == 9
