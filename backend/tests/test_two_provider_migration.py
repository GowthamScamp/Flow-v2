"""Settings migrations leave two model providers: Ollama and OpenRouter (ADR-035).

Profiles of any other kind are archived, never deleted -- a conversation that
used one still opens and asks to be rebound -- and every setting that named one
is cleared, so nothing tries to start a model that can no longer run.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest

from app.llm.errors import ProviderConfigurationError
from app.llm.factory import build_provider_client
from app.settings import (
    MemorySecretStore,
    ProviderProfile,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
)
from app.settings.store import SCHEMA_VERSION


def _rewind(database, version, **settings):
    """Make a current database look as if it was last opened at ``version``."""

    with closing(sqlite3.connect(database)) as connection, connection:
        row = connection.execute(
            "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
        ).fetchone()
        payload = json.loads(row[0])
        for key, value in settings.items():
            section, _, field = key.partition("__")
            if field:
                payload[section][field] = value
            else:
                payload[section] = value
        connection.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )
        connection.execute(
            "DELETE FROM settings_migrations WHERE version > ?", (version,)
        )
        connection.execute(f"PRAGMA user_version = {version}")


def _row(database, provider_id):
    with closing(sqlite3.connect(database)) as connection:
        connection.row_factory = sqlite3.Row
        row = connection.execute(
            "SELECT kind, enabled, archived, secret_ref "
            "FROM provider_profiles WHERE id = ?",
            (provider_id,),
        ).fetchone()
    return dict(row)


def test_v4_path_archives_legacy_profiles_and_the_vllm_it_converted(tmp_path):
    database = tmp_path / "settings.db"
    initial = SettingsStore(database)
    initial.save_provider(
        ProviderProfile(
            id="anthropic-old",
            name="Historical Anthropic",
            kind="anthropic",
            base_url="https://api.anthropic.com",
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
    with closing(sqlite3.connect(database)) as connection, connection:
        payload = json.loads(
            connection.execute(
                "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
            ).fetchone()[0]
        )
        payload.pop("onboarding_completed", None)
        connection.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )
    _rewind(database, 3, selected_provider_id="vllm-old")

    migrated = SettingsStore(database)
    service = SettingsService(migrated, MemorySecretStore())

    assert migrated.schema_version == SCHEMA_VERSION
    assert service.list_providers() == []
    assert migrated.get_settings().selected_provider_id is None
    assert migrated.get_settings().onboarding_completed is True
    # v4 turned the old local profile into vLLM; v12 retired vLLM itself.
    assert _row(database, "vllm-old") == {
        "kind": "vllm",
        "enabled": 0,
        "archived": 1,
        "secret_ref": None,
    }
    assert _row(database, "anthropic-old") == {
        "kind": "anthropic",
        "enabled": 0,
        "archived": 1,
        "secret_ref": "memory:historical-secret",
    }


def test_v12_retires_every_kind_but_ollama_and_openrouter(tmp_path):
    database = tmp_path / "settings.db"
    initial = SettingsStore(database)
    for profile in (
        ProviderProfile(id="local", name="Ollama", kind="ollama", model="qwen3:8b"),
        ProviderProfile(
            id="cloud",
            name="OpenRouter",
            kind="openrouter",
            model="openrouter/free",
            secret_ref="memory:openrouter-key",
        ),
        ProviderProfile(
            id="gpu",
            name="vLLM",
            kind="vllm",
            base_url="http://127.0.0.1:8000/v1",
            model="served",
        ),
        ProviderProfile(
            id="claude",
            name="Anthropic",
            kind="anthropic",
            base_url="https://api.anthropic.com",
            model="claude-haiku-4-5",
            secret_ref="memory:anthropic-key",
        ),
        ProviderProfile(
            id="gateway",
            name="Gateway",
            kind="openai_compatible",
            base_url="https://gateway.example.com/v1",
            model="m",
        ),
    ):
        initial.save_provider(profile)
    with closing(sqlite3.connect(database)) as connection, connection:
        # The v11 layout: vLLM profiles kept their runtime settings in a column.
        connection.execute(
            "ALTER TABLE provider_profiles ADD COLUMN runtime_config_json TEXT"
        )
        connection.execute(
            "UPDATE provider_profiles SET runtime_config_json = ? WHERE id = 'gpu'",
            ('{"mode":"external","served_model_name":""}',),
        )
    _rewind(
        database,
        11,
        selected_provider_id="gpu",
        agent__compaction_provider_id="claude",
        research__worker_provider_id="cloud",
    )

    migrated = SettingsStore(database)
    service = SettingsService(migrated, MemorySecretStore())

    assert [profile.id for profile in service.list_providers()] == ["local", "cloud"]
    for provider_id in ("gpu", "claude", "gateway"):
        row = _row(database, provider_id)
        assert (row["enabled"], row["archived"]) == (0, 1), provider_id
    settings = migrated.get_settings()
    assert settings.selected_provider_id is None
    assert settings.agent.compaction_provider_id is None
    # A setting that names a provider that is still offered is kept.
    assert settings.research.worker_provider_id == "cloud"
    with closing(sqlite3.connect(database)) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(provider_profiles)")
        }
    assert "runtime_config_json" not in columns
    # The profile still loads, as the snapshot of the conversations that used it.
    assert migrated.get_provider("gpu").kind.value == "vllm"


def test_the_keys_of_retired_profiles_leave_the_credential_store(tmp_path):
    store = SettingsStore(tmp_path / "settings.db")
    secrets = MemorySecretStore()
    anthropic_ref = secrets.put("fixture-anthropic-key")
    openrouter_ref = secrets.put("fixture-openrouter-key")
    store.save_provider(
        ProviderProfile(
            id="claude",
            name="Anthropic",
            kind="anthropic",
            base_url="https://api.anthropic.com",
            model="claude-haiku-4-5",
            secret_ref=anthropic_ref,
            archived=True,
            enabled=False,
        )
    )
    store.save_provider(
        ProviderProfile(
            id="cloud",
            name="OpenRouter",
            kind="openrouter",
            model="openrouter/free",
            secret_ref=openrouter_ref,
        )
    )
    service = SettingsService(store, secrets)

    assert service.forget_retired_credentials() == 1
    assert service.forget_retired_credentials() == 0

    assert secrets.get(anthropic_ref) is None
    assert store.get_provider("claude").secret_ref is None
    assert secrets.get(openrouter_ref) == "fixture-openrouter-key"
    assert store.get_provider("cloud").secret_ref == openrouter_ref


def test_an_archived_profile_is_never_reactivated(tmp_path):
    store = SettingsStore(tmp_path / "settings.db")
    historical = ProviderProfile(
        id="historical",
        name="Historical",
        kind="openai_compatible",
        base_url="http://localhost:1234/v1",
        model="old-model",
        archived=True,
        enabled=True,
    )
    store.save_provider(historical)
    service = SettingsService(store, MemorySecretStore())

    created = service.create_provider(ProviderProfileCreate(name="New", kind="ollama"))

    assert [profile.id for profile in service.list_providers()] == [created.id]
    assert store.get_provider("historical").archived
    with pytest.raises(ProviderConfigurationError) as raised:
        build_provider_client(historical, api_key="fixture-key")
    assert raised.value.code == "provider_disabled"


@pytest.mark.parametrize("kind", ["vllm", "anthropic", "openai_compatible"])
def test_a_retired_kind_cannot_be_created(kind):
    with pytest.raises(ValueError):
        ProviderProfileCreate(name="Old", kind=kind, base_url="https://x.example/v1")
