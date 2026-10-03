from __future__ import annotations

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
    assert SCHEMA_VERSION == 10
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
    monkeypatch.setenv("OPEN_FRIDAY_TAVILY_TEST_KEY", "from-environment")
    attached = service.attach_search_environment_secret(
        "first", "OPEN_FRIDAY_TAVILY_TEST_KEY"
    )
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
        SearchProfileCreate(
            name="Strict",
            kind="tavily",
            unexpected="field",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError, match="cannot be used together"):
        SearchProfileUpdate(api_key="secret", clear_api_key=True)
    with pytest.raises(ValidationError, match="do not accept API-key credentials"):
        SearchProfile(
            name="Local",
            kind="searxng",
            secret_ref="memory:opaque-reference",
        )


def test_perplexica_model_overrides_survive_a_reload(tmp_path):
    # These five fields reach the wire in `PerplexicaSearchProvider`, but the
    # v6 table had no columns for them: the API echoed them back on create and
    # dropped them on every read afterwards, so every search silently ran with
    # Perplexica's default models. Nothing exercised a perplexica profile
    # through the store, which is why it shipped.
    db_path = tmp_path / "settings.db"
    service = SettingsService(SettingsStore(db_path), MemorySecretStore())
    service.create_search_profile(
        SearchProfileCreate(
            id="px",
            name="Perplexica",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            chat_provider="ollama",
            chat_model="qwen2.5:14b",
            embedding_provider="ollama",
            embedding_model="nomic-embed-text",
            optimization_mode="quality",
        )
    )

    # A fresh store over the same file: nothing may be served from memory.
    reloaded = SettingsStore(db_path).get_search_profile("px")

    assert reloaded.chat_provider == "ollama"
    assert reloaded.chat_model == "qwen2.5:14b"
    assert reloaded.embedding_provider == "ollama"
    assert reloaded.embedding_model == "nomic-embed-text"
    assert reloaded.optimization_mode == "quality"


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
    # No overrides were given, so the model default has to survive the trip.
    assert reloaded.optimization_mode == "balanced"
    assert reloaded.chat_model is None


def test_v6_database_gains_the_override_columns_without_losing_profiles(tmp_path):
    db_path = tmp_path / "settings.db"
    service = SettingsService(SettingsStore(db_path), MemorySecretStore())
    service.create_search_profile(
        SearchProfileCreate(
            id="px",
            name="Perplexica",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            chat_model="qwen2.5:14b",
        )
    )

    # Rewind to a v6 database: the columns did not exist, so drop them and put
    # the version marker back.
    with closing(sqlite3.connect(db_path)) as connection, connection:
        for column in (
            "chat_provider",
            "chat_model",
            "embedding_provider",
            "embedding_model",
            "optimization_mode",
        ):
            connection.execute(f"ALTER TABLE search_profiles DROP COLUMN {column}")
        connection.execute("DELETE FROM settings_migrations WHERE version = 7")
        connection.execute("PRAGMA user_version = 6")

    migrated = SettingsStore(db_path)

    assert migrated.schema_version == SCHEMA_VERSION
    profile = migrated.get_search_profile("px")
    assert profile.name == "Perplexica"
    # The override is gone — it was never stored in v6 — but the row survives
    # and the non-nullable Literal is backfilled rather than reading NULL.
    assert profile.chat_model is None
    assert profile.optimization_mode == "balanced"


def test_a_v7_database_is_refused_by_a_v6_binary(tmp_path, monkeypatch):
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path)

    monkeypatch.setattr("app.settings.store.SCHEMA_VERSION", 6)
    with pytest.raises(Exception) as excinfo:
        SettingsStore(db_path)

    assert "newer than supported" in str(excinfo.value)


# -- source scoping and analyst framing persist -----------------------------


def test_search_profile_defaults_to_the_open_web():
    profile = SearchProfile(
        name="Local Perplexica",
        kind=SearchProfileKind.PERPLEXICA,
        base_url="http://127.0.0.1:3000",
    )

    assert profile.sources == ["web"]
    assert profile.system_instructions is None


def test_search_profile_accepts_academic_and_discussion_scoping():
    profile = SearchProfile(
        name="Scholar",
        kind=SearchProfileKind.PERPLEXICA,
        base_url="http://127.0.0.1:3000",
        sources=["academic", "discussions"],
        system_instructions="  Separate verified evidence from inference.  ",
    )

    assert profile.sources == ["academic", "discussions"]
    # Stored trimmed: leading whitespace would be sent verbatim to Perplexica.
    assert profile.system_instructions == "Separate verified evidence from inference."


def test_search_profile_refuses_an_unknown_source():
    with pytest.raises(ValidationError):
        SearchProfile(
            name="Bad",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            sources=["telepathy"],
        )


def test_search_profile_refuses_an_empty_source_list():
    # An empty list is not "the default"; Perplexica rejects it outright.
    with pytest.raises(ValidationError):
        SearchProfile(
            name="Empty",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            sources=[],
        )


def test_search_profile_deduplicates_sources():
    profile = SearchProfile(
        name="Dupes",
        kind=SearchProfileKind.PERPLEXICA,
        base_url="http://127.0.0.1:3000",
        sources=["web", "web", "academic"],
    )

    assert profile.sources == ["web", "academic"]


def test_a_v8_database_gains_source_scoping_without_losing_profiles(tmp_path):
    """An existing install must keep behaving exactly as it did.

    The new columns are left NULL rather than backfilled, and the row reader
    maps that to the model default -- so a profile written before v9 still
    searches the open web and sends no framing, which is what it did before.
    """

    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_search_profile(
        SearchProfile(
            id="px",
            name="Perplexica",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
        )
    )

    with closing(sqlite3.connect(db_path)) as connection, connection:
        for column in ("sources", "system_instructions"):
            connection.execute(f"ALTER TABLE search_profiles DROP COLUMN {column}")
        connection.execute("DELETE FROM settings_migrations WHERE version = 9")
        connection.execute("PRAGMA user_version = 8")

    migrated = SettingsStore(db_path)

    assert migrated.schema_version == SCHEMA_VERSION
    profile = migrated.get_search_profile("px")
    assert profile.name == "Perplexica"
    assert profile.sources == ["web"]
    assert profile.system_instructions is None


def test_an_unreadable_sources_column_falls_back_to_the_default(tmp_path):
    # Another tool, or a partially written row, must not make the profile
    # unloadable -- an unparseable value means "unset", not "broken".
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_search_profile(
        SearchProfile(
            id="px",
            name="Perplexica",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            sources=["academic"],
        )
    )
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            "UPDATE search_profiles SET sources = 'not json' WHERE id = 'px'"
        )

    assert SettingsStore(db_path).get_search_profile("px").sources == ["web"]


def test_source_scoping_survives_a_reload(tmp_path):
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path).save_search_profile(
        SearchProfile(
            id="px",
            name="Perplexica",
            kind=SearchProfileKind.PERPLEXICA,
            base_url="http://127.0.0.1:3000",
            sources=["academic", "discussions"],
            system_instructions="Weigh evidence quality explicitly.",
        )
    )

    profile = SettingsStore(db_path).get_search_profile("px")
    assert profile.sources == ["academic", "discussions"]
    assert profile.system_instructions == "Weigh evidence quality explicitly."
