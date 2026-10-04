from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import ClassVar

import pytest
from pydantic import ValidationError

from app.settings import (
    SCHEMA_VERSION,
    AppSettings,
    CompositeSecretStore,
    EnvironmentSecretStore,
    ExecutionProfile,
    KeyringSecretStore,
    MemorySecretStore,
    ProviderKind,
    ProviderProfile,
    ProviderProfileCreate,
    ProviderProfileUpdate,
    SecretStoreError,
    SettingsConflictError,
    SettingsService,
    SettingsStore,
    WindowsCredentialSecretStore,
    WorkspaceProfileCreate,
)


def test_settings_store_migrates_and_persists_profiles(tmp_path):
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    assert store.schema_version == SCHEMA_VERSION
    assert store.get_settings().default_permission_mode.value == "supervised"

    profile = ProviderProfile(
        id="local",
        name="Local Ollama",
        kind=ProviderKind.OLLAMA,
        model="qwen3:8b",
    )
    store.save_provider(profile)

    reopened = SettingsStore(db_path)
    loaded = reopened.get_provider("local")
    assert loaded.base_url == "http://127.0.0.1:11434"
    assert loaded.model == "qwen3:8b"

    with closing(sqlite3.connect(db_path)) as conn, conn:
        journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert journal_mode.lower() == "wal"


def test_service_masks_secret_and_never_persists_plaintext(tmp_path):
    secret_store = MemorySecretStore()
    service = SettingsService(SettingsStore(tmp_path / "settings.db"), secret_store)
    public = service.create_provider(
        ProviderProfileCreate(
            id="cloud",
            name="OpenRouter",
            kind="openrouter",
            model="agent-model",
            api_key="super-secret-value",
        )
    )

    assert public.base_url == "https://openrouter.ai/api/v1"
    assert public.api_key_configured is True
    assert public.api_key_masked == "********"
    serialized = public.model_dump_json()
    assert "super-secret-value" not in serialized
    assert "secret_ref" not in serialized
    assert service.resolve_provider_secret("cloud") == "super-secret-value"

    on_disk = b"".join(
        path.read_bytes() for path in tmp_path.iterdir() if path.is_file()
    )
    assert b"super-secret-value" not in on_disk

    cleared = service.update_provider(
        "cloud", ProviderProfileUpdate(clear_api_key=True)
    )
    assert cleared.api_key_configured is False
    assert service.resolve_provider_secret("cloud") is None


def test_provider_key_rotation_does_not_mutate_committed_secret_on_db_failure(
    tmp_path, monkeypatch
):
    secret_store = MemorySecretStore()
    settings_store = SettingsStore(tmp_path / "settings.db")
    service = SettingsService(settings_store, secret_store)
    service.create_provider(
        ProviderProfileCreate(
            id="cloud",
            name="OpenRouter",
            kind="openrouter",
            model="agent-model",
            api_key="old-secret",
        )
    )
    committed_ref = service.get_provider_profile("cloud").secret_ref

    def fail_save(_profile):
        raise sqlite3.OperationalError("simulated write failure")

    monkeypatch.setattr(settings_store, "save_provider", fail_save)
    with pytest.raises(sqlite3.OperationalError, match="simulated write failure"):
        service.update_provider(
            "cloud",
            ProviderProfileUpdate(api_key="replacement-secret"),
        )

    assert service.get_provider_profile("cloud").secret_ref == committed_ref
    assert secret_store.get(committed_ref) == "old-secret"


def test_environment_secret_is_explicit_and_read_only(monkeypatch):
    store = EnvironmentSecretStore()
    monkeypatch.setenv("OPEN_FRIDAY_TEST_KEY", "  key-from-env  ")
    ref = store.reference("OPEN_FRIDAY_TEST_KEY")
    assert ref == "env:OPEN_FRIDAY_TEST_KEY"
    assert store.get(ref) == "key-from-env"
    with pytest.raises(ValueError):
        store.reference("Path")


def test_keyring_secret_store_uses_opaque_account_reference():
    class FakeKeyring:
        values: ClassVar[dict[str, object]] = {}

        @classmethod
        def set_password(cls, service, account, value):
            cls.values[(service, account)] = value

        @classmethod
        def get_password(cls, service, account):
            return cls.values.get((service, account))

        @classmethod
        def delete_password(cls, service, account):
            cls.values.pop((service, account), None)

    store = KeyringSecretStore(service_name="TEST", backend=FakeKeyring)
    ref = store.put("credential")
    assert ref.startswith("keyring:")
    assert "credential" not in ref
    assert store.get(ref) == "credential"
    store.delete(ref)
    assert store.get(ref) is None


def test_composite_store_falls_back_to_process_memory_when_keyring_is_locked():
    class LockedStore:
        def put(self, value, *, reference=None):
            from app.settings import SecretStoreError

            raise SecretStoreError("locked")

        def get(self, reference):
            return None

        def delete(self, reference):
            return None

    store = CompositeSecretStore(keyring_store=LockedStore())
    ref = store.put("temporary")
    assert ref.startswith("memory:")
    assert store.get(ref) == "temporary"


def test_windows_credential_store_uses_opaque_durable_reference():
    class FakeWindowsApi:
        def __init__(self):
            self.values = {}

        def write(self, target, account, value):
            self.values[target] = (account, value)

        def read(self, target):
            stored = self.values.get(target)
            return stored[1] if stored else None

        def delete(self, target):
            self.values.pop(target, None)

    api = FakeWindowsApi()
    store = WindowsCredentialSecretStore(service_name="TEST", api=api)
    ref = store.put("native-credential")

    assert ref.startswith("keyring:")
    assert "native-credential" not in ref
    assert store.get(ref) == "native-credential"
    assert all("native-credential" not in target for target in api.values)

    store.delete(ref)
    assert store.get(ref) is None


def test_composite_store_can_fail_closed_when_durable_storage_is_locked():
    class LockedStore:
        def put(self, value, *, reference=None):
            from app.settings import SecretStoreError

            raise SecretStoreError("locked")

        def get(self, reference):
            return None

        def delete(self, reference):
            return None

    store = CompositeSecretStore(
        keyring_store=LockedStore(),
        fallback_on_durable_error=False,
    )
    with pytest.raises(SecretStoreError, match="locked"):
        store.put("must-persist")


def test_workspace_registration_and_selected_settings(tmp_path):
    workspace = tmp_path / "project"
    workspace.mkdir()
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    saved_workspace = service.create_workspace(
        WorkspaceProfileCreate(
            id="project",
            name="Project",
            path=workspace,
            execution_profile=ExecutionProfile.NO_EXEC,
        )
    )
    provider = service.create_provider(
        ProviderProfileCreate(
            id="ollama",
            name="Ollama",
            kind="ollama",
            model="qwen3:8b",
        )
    )
    settings = AppSettings(
        selected_provider_id=provider.id,
        selected_workspace_id=saved_workspace.id,
    )
    saved = service.save_settings(settings)
    assert saved.selected_provider_id == "ollama"
    assert saved.selected_workspace_id == "project"

    service.delete_provider("ollama")
    assert service.get_settings().selected_provider_id is None


def test_duplicate_names_are_rejected_case_insensitively(tmp_path):
    store = SettingsStore(tmp_path / "settings.db")
    store.save_provider(ProviderProfile(id="one", name="Local", kind="ollama"))
    with pytest.raises(SettingsConflictError):
        store.save_provider(ProviderProfile(id="two", name="local", kind="ollama"))


def test_official_openai_base_url_is_canonicalized_to_v1():
    profile = ProviderProfile(
        name="OpenAI", kind="openai_compatible", base_url="https://api.openai.com"
    )
    assert profile.base_url == "https://api.openai.com/v1"


def test_local_openai_compatible_is_loopback_only_and_needs_no_secret():
    profile = ProviderProfile(
        name="LM Studio",
        kind="local_openai_compatible",
        base_url="http://localhost:1234/v1/",
        model="local-model",
    )
    assert profile.base_url == "http://localhost:1234/v1"
    assert profile.secret_ref is None

    with pytest.raises(ValidationError):
        ProviderProfile(
            name="Unsafe local",
            kind="local_openai_compatible",
            base_url="http://192.168.1.10:1234/v1",
        )


@pytest.mark.parametrize(
    ("kind", "url"),
    [
        ("ollama", "http://192.168.1.20:11434"),
        ("ollama", "http://localhost:11434/api"),
        ("anthropic", "http://api.anthropic.com"),
        ("openai_compatible", "https://169.254.169.254/v1"),
        ("openai_compatible", "https://2130706433/v1"),
        ("openai_compatible", "https://127.1/v1"),
        ("openai_compatible", "https://user:password@example.com/v1"),
        ("openai_compatible", "https://api.example.com/v1?token=x"),
    ],
)
def test_provider_base_url_rejects_unsafe_targets(kind, url):
    with pytest.raises(ValidationError):
        ProviderProfile(name="unsafe", kind=kind, base_url=url)
