from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest
from pydantic import ValidationError

from app.settings import (
    SCHEMA_VERSION,
    CompositeSecretStore,
    MemorySecretStore,
    ProviderKind,
    ProviderProfile,
    ResearchSettings,
    SearchProfile,
    SearchProfileCreate,
    SearchProfileKind,
    SearchProfileUpdate,
    SettingsConflictError,
    SettingsService,
    SettingsStore,
    SettingsValidationError,
)


def test_schema_v1_database_migrates_search_profiles_without_losing_data(tmp_path):
    db_path = tmp_path / "settings.db"
    initial = SettingsStore(db_path)
    initial.save_provider(
        ProviderProfile(id="local", name="Local", kind=ProviderKind.OLLAMA)
    )

    # Recreate the state of a database produced before search profiles existed.
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("DROP TABLE search_profiles")
        connection.execute("DELETE FROM settings_migrations WHERE version = 2")
        connection.execute("PRAGMA user_version = 1")

    migrated = SettingsStore(db_path)
    assert SCHEMA_VERSION == 13
    assert migrated.schema_version == SCHEMA_VERSION
    assert migrated.get_provider("local").name == "Local"
    assert migrated.list_search_profiles() == []
    with closing(sqlite3.connect(db_path)) as connection, connection:
        migration = connection.execute(
            "SELECT version FROM settings_migrations WHERE version = 2"
        ).fetchone()
        table = connection.execute(
            "SELECT name FROM sqlite_master WHERE "
            "type = 'table' AND name = "
            "'search_profiles'"
        ).fetchone()
    assert migration == (2,)
    assert table == ("search_profiles",)


def test_tavily_profile_secret_is_masked_rotated_selected_and_deleted(tmp_path):
    secret_store = MemorySecretStore()
    service = SettingsService(SettingsStore(tmp_path / "settings.db"), secret_store)
    public = service.create_search_profile(
        SearchProfileCreate(
            id="tavily",
            name="Tavily",
            kind="tavily",
            base_url="https://api.tavily.com/search/",
            api_key="tvly-initial-secret",
            max_results=20,
        )
    )

    assert public.base_url == "https://api.tavily.com"
    assert public.api_key_configured is True
    assert public.api_key_masked == "********"
    assert "secret_ref" not in public.model_dump()
    assert "api_key" not in public.model_dump()
    assert "tvly-initial-secret" not in public.model_dump_json()
    assert service.resolve_search_secret("tavily") == "tvly-initial-secret"
    old_ref = service.get_search_profile_record("tavily").secret_ref
    assert old_ref is not None

    rotated = service.update_search_profile(
        "tavily", SearchProfileUpdate(api_key="tvly-rotated-secret")
    )
    assert rotated.api_key_configured is True
    assert service.resolve_search_secret("tavily") == "tvly-rotated-secret"
    assert secret_store.get(old_ref) is None

    rotated_ref = service.get_search_profile_record("tavily").secret_ref
    cleared = service.update_search_profile(
        "tavily", SearchProfileUpdate(clear_api_key=True)
    )
    assert cleared.api_key_configured is False
    assert service.resolve_search_secret("tavily") is None
    assert rotated_ref is not None
    assert secret_store.get(rotated_ref) is None
    service.update_search_profile(
        "tavily", SearchProfileUpdate(api_key="tvly-final-secret")
    )

    settings = service.get_settings()
    settings.research.selected_search_profile_id = "tavily"
    service.save_settings(settings)
    assert service.get_selected_search_profile().id == "tavily"

    on_disk = b"".join(
        path.read_bytes() for path in tmp_path.iterdir() if path.is_file()
    )
    assert b"tvly-initial-secret" not in on_disk
    assert b"tvly-rotated-secret" not in on_disk
    assert b"tvly-final-secret" not in on_disk

    current_ref = service.get_search_profile_record("tavily").secret_ref
    deleted = service.delete_search_profile("tavily")
    assert deleted.api_key_configured is False
    assert service.get_settings().research.selected_search_profile_id is None
    assert current_ref is not None
    assert secret_store.get(current_ref) is None


def test_searxng_profile_persists_without_credentials_and_canonicalizes_search_path(
    tmp_path,
):
    db_path = tmp_path / "settings.db"
    service = SettingsService(SettingsStore(db_path), MemorySecretStore())
    public = service.create_search_profile(
        SearchProfileCreate(
            id="local-search",
            name="Local SearXNG",
            kind=SearchProfileKind.SEARXNG,
            base_url="http://127.0.0.1:8888/searx/search/",
            max_results=15,
            timeout_seconds=12.5,
        )
    )

    assert public.base_url == "http://127.0.0.1:8888/searx"
    assert public.api_key_configured is False
    assert public.api_key_masked is None
    assert "secret_ref" not in public.model_dump()
    updated = service.update_search_profile(
        "local-search",
        SearchProfileUpdate(max_results=30, timeout_seconds=30, enabled=False),
    )
    assert updated.max_results == 30
    assert updated.enabled is False

    reopened = SettingsService(SettingsStore(db_path), MemorySecretStore())
    persisted = reopened.get_search_profile("local-search")
    assert persisted.base_url == "http://127.0.0.1:8888/searx"
    assert persisted.timeout_seconds == 30
    assert reopened.list_search_profiles(enabled_only=True) == []
    with pytest.raises(SettingsValidationError, match="do not use API keys"):
        reopened.create_search_profile(
            SearchProfileCreate(
                name="Invalid key",
                kind="searxng",
                api_key="must-not-be-stored",
            )
        )


def test_search_profile_environment_secret_and_duplicate_names(tmp_path, monkeypatch):
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), CompositeSecretStore()
    )
    service.create_search_profile(
        SearchProfileCreate(id="first", name="Research", kind="tavily")
    )
    monkeypatch.setenv("FLOW_TAVILY_TEST_KEY", "from-environment")
    attached = service.attach_search_environment_secret("first", "FLOW_TAVILY_TEST_KEY")
    assert attached.api_key_configured is True
    assert service.resolve_search_secret("first") == "from-environment"

    with pytest.raises(SettingsConflictError):
        service.create_search_profile(
            SearchProfileCreate(id="second", name="research", kind="tavily")
        )


@pytest.mark.parametrize(
    ("kind", "url"),
    [
        ("tavily", "http://api.tavily.com"),
        ("tavily", "https://attacker.example/search"),
        ("tavily", "https://api.tavily.com:8443"),
        ("tavily", "https://api.tavily.com/private"),
        ("searxng", "http://search.example.com"),
        ("searxng", "http://169.254.169.254/latest/meta-data"),
        ("searxng", "http://2130706433:8080"),
        ("searxng", "http://user:password@127.0.0.1:8080"),
        ("searxng", "http://127.0.0.1:8080?token=secret"),
    ],
)
def test_search_profile_rejects_unsafe_base_urls(kind, url):
    with pytest.raises(ValidationError):
        SearchProfile(name="Unsafe", kind=kind, base_url=url)


def test_search_profile_models_are_strict_and_searxng_rejects_secret_refs():
    ipv6 = SearchProfile(
        name="IPv6 local", kind="searxng", base_url="http://[::1]:8080/search"
    )
    assert ipv6.base_url == "http://[::1]:8080"

    with pytest.raises(ValidationError):
        SearchProfileCreate.model_validate(
            {"name": "Strict", "kind": "tavily", "unexpected": "field"}
        )
    with pytest.raises(ValidationError, match="cannot be used together"):
        SearchProfileUpdate(api_key="secret", clear_api_key=True)
    with pytest.raises(ValidationError, match="do not accept API-key credentials"):
        SearchProfile(
            name="Local",
            kind="searxng",
            secret_ref="memory:opaque-reference",
        )


def test_duckduckgo_profile_round_trips(tmp_path):
    db_path = tmp_path / "settings.db"
    service = SettingsService(SettingsStore(db_path), MemorySecretStore())
    service.create_search_profile(
        SearchProfileCreate(
            id="ddg", name="DuckDuckGo", kind=SearchProfileKind.DUCKDUCKGO
        )
    )

    reloaded = SettingsStore(db_path).get_search_profile("ddg")

    assert reloaded.kind is SearchProfileKind.DUCKDUCKGO
    assert reloaded.base_url == "https://html.duckduckgo.com"


def test_a_v7_database_is_refused_by_a_v6_binary(tmp_path, monkeypatch):
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path)

    monkeypatch.setattr("app.settings.store.SCHEMA_VERSION", 6)
    with pytest.raises(Exception) as excinfo:
        SettingsStore(db_path)

    assert "newer than supported" in str(excinfo.value)


# -- Perplexica removed (ADR-037) --------------------------------------------

_PERPLEXICA_COLUMNS = (
    "chat_provider TEXT",
    "chat_model TEXT",
    "embedding_provider TEXT",
    "embedding_model TEXT",
    "optimization_mode TEXT NOT NULL DEFAULT 'balanced'",
    "sources TEXT",
    "system_instructions TEXT",
)


def test_v13_removes_perplexica_its_columns_and_the_choice_of_it(tmp_path):
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_search_profile(
        SearchProfile(
            id="sx", name="SearXNG", kind="searxng", base_url="http://127.0.0.1:8080"
        )
    )
    settings = store.get_settings()
    with closing(sqlite3.connect(db_path)) as connection, connection:
        # The v12 layout, with a Perplexica profile chosen for research.
        for ddl in _PERPLEXICA_COLUMNS:
            connection.execute(f"ALTER TABLE search_profiles ADD COLUMN {ddl}")
        connection.execute(
            "INSERT INTO search_profiles (id, name, kind, base_url, max_results, "
            "timeout_seconds, enabled, last_health, created_at, updated_at, "
            "chat_model, sources) VALUES ('px', 'Perplexica', 'perplexica', "
            "'http://127.0.0.1:3000', 10, 20.0, 1, 'unknown', ?, ?, 'qwen', "
            "'[\"web\"]')",
            (settings.updated_at.isoformat(), settings.updated_at.isoformat()),
        )
        payload = settings.model_dump(mode="json")
        payload["research"]["selected_search_profile_id"] = "px"
        payload["research"]["search_backend"] = "perplexica"
        connection.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )
        connection.execute("DELETE FROM settings_migrations WHERE version > 12")
        connection.execute("PRAGMA user_version = 12")

    migrated = SettingsStore(db_path)

    assert migrated.schema_version == SCHEMA_VERSION
    assert [profile.id for profile in migrated.list_search_profiles()] == ["sx"]
    research = migrated.get_settings().research
    assert research.selected_search_profile_id is None
    assert research.search_backend == "disabled"
    with closing(sqlite3.connect(db_path)) as connection:
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(search_profiles)")
        }
    assert not {ddl.split()[0] for ddl in _PERPLEXICA_COLUMNS} & columns


def test_v13_keeps_a_research_choice_that_still_exists(tmp_path):
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_search_profile(
        SearchProfile(
            id="sx", name="SearXNG", kind="searxng", base_url="http://127.0.0.1:8080"
        )
    )
    settings = store.get_settings()
    settings.research.selected_search_profile_id = "sx"
    settings.research.search_backend = "searxng"
    store.save_settings(settings)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("DELETE FROM settings_migrations WHERE version > 12")
        connection.execute("PRAGMA user_version = 12")

    research = SettingsStore(db_path).get_settings().research

    assert research.selected_search_profile_id == "sx"
    assert research.search_backend == "searxng"


def test_perplexica_can_no_longer_be_configured():
    with pytest.raises(ValidationError):
        SearchProfileCreate(name="Perplexica", kind="perplexica")
    with pytest.raises(ValidationError):
        SearchProfileCreate(name="Scoped", kind="searxng", sources=["academic"])


def test_an_old_snapshot_with_perplexica_fields_still_loads():
    profile = SearchProfile.model_validate(
        {
            "name": "SearXNG",
            "kind": "searxng",
            "base_url": "http://127.0.0.1:8080",
            "optimization_mode": "balanced",
            "sources": ["web"],
            "system_instructions": None,
        }
    )

    assert profile.kind is SearchProfileKind.SEARXNG


def test_a_stored_perplexica_backend_reads_as_disabled():
    assert ResearchSettings(search_backend="perplexica").search_backend == "disabled"
