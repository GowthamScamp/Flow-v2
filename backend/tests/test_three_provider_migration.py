from __future__ import annotations

import json
import sqlite3
from contextlib import closing

from app.settings import (
    MemorySecretStore,
    ProviderProfile,
    SettingsService,
    SettingsStore,
)


def test_v4_migration_archives_legacy_profiles_and_converts_vllm(tmp_path):
    database = tmp_path / "settings.db"
    initial = SettingsStore(database)
    initial.save_provider(
        ProviderProfile(
            id="anthropic-old",
            name="Historical Anthropic",
            kind="anthropic",
            model="historical-model",
            secret_ref="memory:historical-secret",
        )
    )
    initial.save_provider(
        ProviderProfile(
            id="vllm-old",
            name="Local vLLM",
            kind="local_openai_compatible",
            base_url="http://127.0.0.1:8000/v1",
            model="local-model",
        )
    )
    settings = initial.get_settings().model_dump(mode="json")
    settings.pop("onboarding_completed", None)
    settings["selected_provider_id"] = "anthropic-old"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(settings),),
        )
        connection.execute("DELETE FROM settings_migrations WHERE version = 4")
        connection.execute("PRAGMA user_version = 3")

    migrated = SettingsStore(database)
    service = SettingsService(migrated, MemorySecretStore())

    visible = service.list_providers()
    assert [(profile.id, profile.kind.value) for profile in visible] == [
        ("vllm-old", "vllm")
    ]
    assert visible[0].runtime is not None
    assert visible[0].runtime.mode.value == "external"
    assert migrated.get_settings().selected_provider_id is None
    assert migrated.get_settings().onboarding_completed is True

    with closing(sqlite3.connect(database)) as connection, connection:
        connection.row_factory = sqlite3.Row
        archived = connection.execute(
            "SELECT kind, enabled, archived, secret_ref "
            "FROM provider_profiles WHERE id = 'anthropic-old'"
        ).fetchone()
    assert dict(archived) == {
        "kind": "anthropic",
        "enabled": 0,
        "archived": 1,
        "secret_ref": "memory:historical-secret",
    }
