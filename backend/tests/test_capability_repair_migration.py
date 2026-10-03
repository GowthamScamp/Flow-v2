"""v8 repairs Ollama profiles wrongly recorded as unable to call tools.

ProviderCapabilities is tri-state by design, but `from_names` used to collapse
"the provider reported nothing" into `tool_calling=False`. That value was then
persisted onto the profile, and `OllamaClient.stream()` refuses tools outright
when it is exactly `False` -- so one Test against a daemon that omits
`capabilities` from /api/show permanently disabled tool calling for that
profile, with a message blaming the model. The code no longer produces the
value; this migration clears the ones already written.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from app.settings import ProviderKind, ProviderProfile, SettingsStore
from app.settings.models import ProviderCapabilities
from app.settings.store import SCHEMA_VERSION


def _capabilities(db_path, provider_id: str) -> dict:
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT capabilities_json FROM provider_profiles WHERE id = ?",
            (provider_id,),
        ).fetchone()
    return json.loads(row["capabilities_json"])


def _rewind_to_v7(db_path, provider_id: str, capabilities: dict) -> None:
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            "UPDATE provider_profiles SET capabilities_json = ? WHERE id = ?",
            (json.dumps(capabilities), provider_id),
        )
        connection.execute("DELETE FROM settings_migrations WHERE version = 8")
        connection.execute("PRAGMA user_version = 7")


def test_v8_clears_a_collapsed_unknown_capability(tmp_path):
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_provider(
        ProviderProfile(id="local", name="Local", kind=ProviderKind.OLLAMA)
    )

    # Exactly what the old from_names([]) wrote: False with an empty raw list.
    _rewind_to_v7(db_path, "local", {"tool_calling": False, "vision": False, "raw": []})

    migrated = SettingsStore(db_path)

    # Against the constant, not a literal: this test is about the v8 capability
    # repair having run, not about which version happens to be newest.
    assert migrated.schema_version == SCHEMA_VERSION
    assert _capabilities(db_path, "local")["tool_calling"] is None
    # And the repaired profile loads with tools no longer refused.
    assert migrated.get_provider("local").capabilities.tool_calling is None


def test_v8_leaves_a_genuine_unsupported_answer_alone(tmp_path):
    """A provider that *did* send a list without "tools" is legitimately False."""

    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_provider(
        ProviderProfile(id="local", name="Local", kind=ProviderKind.OLLAMA)
    )

    _rewind_to_v7(
        db_path,
        "local",
        {"tool_calling": False, "vision": False, "raw": ["completion"]},
    )

    SettingsStore(db_path)

    assert _capabilities(db_path, "local")["tool_calling"] is False


def test_v8_does_not_touch_other_provider_kinds(tmp_path):
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_provider(
        ProviderProfile(
            id="router",
            name="Router",
            kind=ProviderKind.OPENROUTER,
            capabilities=ProviderCapabilities(tool_calling=False),
        )
    )

    _rewind_to_v7(
        db_path, "router", {"tool_calling": False, "vision": False, "raw": []}
    )

    SettingsStore(db_path)

    assert _capabilities(db_path, "router")["tool_calling"] is False
