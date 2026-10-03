"""v10 keeps an existing Qdrant user on the server they already run.

The `backend` field defaults to "local" so a new install gets working semantic
memory with nothing to set up. Applying that default to an existing *enabled*
install would be wrong in a way the user would struggle to diagnose: their
memories are in a Qdrant server, and the app would quietly start writing to an
empty embedded store instead and appear to have forgotten everything.

A disabled install has no memories to strand, so it is left on the new default.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from app.settings import SettingsStore
from app.settings.store import SCHEMA_VERSION


def _rewind_to_v9(db_path, *, enabled: bool) -> None:
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
        ).fetchone()
        payload = json.loads(row["payload_json"])
        payload["memory"]["enabled"] = enabled
        payload["memory"].pop("backend", None)
        connection.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )
        connection.execute("DELETE FROM settings_migrations WHERE version = 10")
        connection.execute("PRAGMA user_version = 9")


def _backend(db_path) -> str:
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
        ).fetchone()
    return json.loads(row["payload_json"])["memory"]["backend"]


def test_an_install_already_using_qdrant_stays_on_the_server(tmp_path):
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path)
    _rewind_to_v9(db_path, enabled=True)

    migrated = SettingsStore(db_path)

    assert migrated.schema_version == SCHEMA_VERSION
    assert _backend(db_path) == "server"
    assert migrated.get_settings().memory.backend == "server"


def test_an_install_with_memory_switched_off_takes_the_new_default(tmp_path):
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path)
    _rewind_to_v9(db_path, enabled=False)

    migrated = SettingsStore(db_path)

    assert _backend(db_path) == "local"
    assert migrated.get_settings().memory.backend == "local"


def test_a_fresh_install_needs_no_server(tmp_path):
    store = SettingsStore(tmp_path / "settings.db")

    assert store.get_settings().memory.backend == "local"
