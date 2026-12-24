"""Settings has several writers, and none may undo another.

The Settings window saves everything as one whole, from the copy it opened with.
Permissions are also changed from their own section and by "Always allow" in a
review, while that copy is still open.
"""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest

from app.settings import (
    AppSettings,
    MemorySecretStore,
    ProviderProfileCreate,
    SearchProfileCreate,
    SecretStoreError,
    SettingsService,
    SettingsStore,
    SettingsStoreError,
    WorkspaceProfileCreate,
)


@pytest.fixture
def service(tmp_path) -> SettingsService:
    return SettingsService(SettingsStore(tmp_path / "settings.db"), MemorySecretStore())


def _wire(settings: AppSettings) -> AppSettings:
    """A copy as the browser holds it: through JSON and back."""

    return AppSettings.model_validate_json(settings.model_dump_json())


def test_changing_the_theme_does_not_undo_a_permission_change(service):
    window = _wire(service.get_settings())

    change = service.get_settings()
    change.permissions.tool_overrides = {"run_command": "deny"}
    change.permissions.workspace_commands = {"w1": ["npm test"]}
    service.save_settings(change)

    window.appearance.theme = "dark"
    saved = service.save_settings(window)

    assert saved.appearance.theme == "dark"
    assert saved.permissions.tool_overrides == {"run_command": "deny"}
    assert saved.permissions.workspace_commands == {"w1": ["npm test"]}


def test_permission_changes_from_both_sides_are_both_kept(service):
    first = service.get_settings()
    first.permissions.workspace_commands = {"w1": ["npm test"]}
    window = _wire(service.save_settings(first))

    change = service.get_settings()
    change.permissions.workspace_commands["w2"] = ["pytest"]
    service.save_settings(change)

    window.permissions.workspace_commands = {}
    window.permissions.auto_verify = False
    saved = service.save_settings(window)

    assert saved.permissions.workspace_commands == {"w2": ["pytest"]}
    assert saved.permissions.auto_verify is False


def test_a_copy_from_before_a_restart_cannot_undo_a_permission_change(tmp_path):
    path = tmp_path / "settings.db"
    before = SettingsService(SettingsStore(path), MemorySecretStore())
    window = _wire(before.get_settings())
    change = before.get_settings()
    change.permissions.tool_overrides = {"run_command": "deny"}
    before.save_settings(change)

    restarted = SettingsService(SettingsStore(path), MemorySecretStore())
    window.appearance.theme = "dark"
    saved = restarted.save_settings(window)

    assert saved.permissions.tool_overrides == {"run_command": "deny"}


def test_a_permission_can_be_removed_by_a_current_copy(service):
    settings = service.get_settings()
    settings.permissions.tool_overrides = {"run_command": "deny"}
    window = _wire(service.save_settings(settings))

    window.permissions.tool_overrides = {}

    assert service.save_settings(window).permissions.tool_overrides == {}


def test_always_allow_does_not_undo_a_setting_saved_meanwhile(service):
    review = service.get_settings()
    window = _wire(service.get_settings())
    window.appearance.theme = "dark"
    window.chat.custom_instructions = "Answer in Tamil."
    service.save_settings(window)

    review.permissions.workspace_commands = {"w1": ["npm test"]}
    saved = service.save_settings(review)

    assert saved.permissions.workspace_commands == {"w1": ["npm test"]}
    assert saved.appearance.theme == "dark"
    assert saved.chat.custom_instructions == "Answer in Tamil."


def test_an_old_copy_can_still_be_saved_after_the_model_it_names_was_deleted(service):
    service.create_provider(
        ProviderProfileCreate(id="local", name="Local", kind="ollama")
    )
    settings = service.get_settings()
    settings.selected_provider_id = "local"
    window = _wire(service.save_settings(settings))
    service.delete_provider("local")

    window.appearance.theme = "dark"
    saved = service.save_settings(window)

    assert saved.appearance.theme == "dark"
    assert saved.selected_provider_id is None


def test_every_save_is_a_later_revision_even_when_the_clock_stands_still(
    service, monkeypatch
):
    from datetime import UTC, datetime

    monkeypatch.setattr(
        "app.settings.store.utc_now", lambda: datetime(2020, 1, 1, tzinfo=UTC)
    )
    revisions = [service.get_settings().updated_at]
    for _ in range(3):
        revisions.append(service.save_settings(service.get_settings()).updated_at)

    assert revisions == sorted(set(revisions))


# -- deleting what the settings name ------------------------------------------------


class _LockedSecrets(MemorySecretStore):
    def delete(self, reference: str) -> None:
        raise SecretStoreError("locked")


def test_deleting_a_provider_never_leaves_settings_that_cannot_be_saved(
    tmp_path, caplog
):
    service = SettingsService(SettingsStore(tmp_path / "s.db"), _LockedSecrets())
    service.create_provider(
        ProviderProfileCreate(
            id="cloud", name="Cloud", kind="openrouter", api_key="secret-value-1"
        )
    )
    settings = service.get_settings()
    settings.selected_provider_id = "cloud"
    settings.agent.compaction_provider_id = "cloud"
    settings.research.worker_provider_id = "cloud"
    service.save_settings(settings)

    with caplog.at_level(logging.WARNING):
        service.delete_provider("cloud")

    after = service.get_settings()
    assert after.selected_provider_id is None
    assert after.agent.compaction_provider_id is None
    assert after.research.worker_provider_id is None
    after.appearance.theme = "dark"
    assert service.save_settings(after).appearance.theme == "dark"
    assert "no longer used" in caplog.text


def test_deleting_a_search_profile_with_a_locked_credential_store(tmp_path):
    service = SettingsService(SettingsStore(tmp_path / "s.db"), _LockedSecrets())
    service.create_search_profile(
        SearchProfileCreate(
            id="web", name="Web", kind="tavily", api_key="secret-value-2"
        )
    )
    settings = service.get_settings()
    settings.research.selected_search_profile_id = "web"
    service.save_settings(settings)

    service.delete_search_profile("web")

    assert service.get_settings().research.selected_search_profile_id is None


def test_deleting_a_folder_deselects_it(service, tmp_path):
    folder = tmp_path / "project"
    folder.mkdir()
    service.create_workspace(WorkspaceProfileCreate(id="w", name="P", path=folder))
    settings = service.get_settings()
    settings.selected_workspace_id = "w"
    service.save_settings(settings)

    service.delete_workspace("w")

    assert service.get_settings().selected_workspace_id is None


# -- settings this version cannot read ----------------------------------------------


def _edit_payload(path, change) -> str:
    with closing(sqlite3.connect(path)) as conn:
        raw = conn.execute("SELECT payload_json FROM app_settings").fetchone()[0]
        payload = json.loads(raw)
        change(payload)
        raw = json.dumps(payload)
        conn.execute("UPDATE app_settings SET payload_json = ?", (raw,))
        conn.commit()
    return raw


def test_one_unreadable_setting_does_not_stop_the_app(tmp_path, caplog):
    path = tmp_path / "settings.db"
    store = SettingsStore(path)
    settings = store.get_settings()
    settings.onboarding_completed = True
    settings.appearance.font_scale = 1.25
    settings.permissions.tool_overrides = {"run_command": "deny"}
    store.save_settings(settings)

    def later_version(payload) -> None:
        payload["appearance"]["theme_family"] = "a-palette-from-later"
        payload["from_a_later_beta"] = {"on": True}
        payload["permissions"]["tool_overrides"]["web_search"] = "perhaps"

    raw = _edit_payload(path, later_version)
    with caplog.at_level(logging.WARNING):
        kept = store.get_settings()

    assert kept.appearance.theme_family == "flow"
    assert kept.appearance.font_scale == 1.25
    assert kept.onboarding_completed is True
    assert kept.permissions.tool_overrides == {"run_command": "deny"}
    assert "appearance.theme_family" in caplog.text
    # What could not be read is kept beside the backups, and read once only.
    copies = list((tmp_path / "backups").glob("settings-invalid-*.json"))
    assert [copy.read_text(encoding="utf-8") for copy in copies] == [raw]
    assert store.get_settings() == kept
    assert len(list((tmp_path / "backups").glob("settings-invalid-*.json"))) == 1


def test_settings_that_are_not_json_are_still_an_error(tmp_path):
    path = tmp_path / "settings.db"
    store = SettingsStore(path)
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("UPDATE app_settings SET payload_json = '{half'")
        conn.commit()

    with pytest.raises(SettingsStoreError):
        store.get_settings()


# -- an address that only looks local ------------------------------------------------


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://mcp.example.com/v1", True),
        ("http://127.0.0.1:3000/mcp", True),
        ("http://localhost:3000/mcp", True),
        ("http://localhost.example.com/mcp", False),
        ("http://127.0.0.1.example.com/mcp", False),
        ("http://localhost@example.com/mcp", False),
        ("http://example.com/mcp", False),
    ],
)
def test_a_remote_server_is_never_reached_unencrypted(url, allowed):
    from app.settings.models import McpServerRecord

    record = {"id": "s", "name": "S", "transport": "http", "url": url}
    if allowed:
        assert McpServerRecord.model_validate(record).url == url
    else:
        with pytest.raises(ValueError, match="https"):
            McpServerRecord.model_validate(record)


def test_two_always_allow_answers_at_once_are_both_kept(service, monkeypatch):
    """Each read the list before the other had saved, and one answer was lost."""

    read = service.store.get_settings
    both_read = threading.Barrier(2)

    def slow_read():
        settings = read()
        with contextlib.suppress(threading.BrokenBarrierError):
            both_read.wait(timeout=0.5)
        return settings

    monkeypatch.setattr(service.store, "get_settings", slow_read)
    with ThreadPoolExecutor(2) as pool:
        added = list(
            pool.map(
                lambda prefix: service.allow_workspace_command("w1", prefix),
                ("npm test", "pytest"),
            )
        )
    monkeypatch.undo()

    assert added == [True, True]
    kept = service.get_settings().permissions.workspace_commands["w1"]
    assert sorted(kept) == ["npm test", "pytest"]
    assert service.allow_workspace_command("w1", "pytest") is False
    assert len(service.get_settings().permissions.workspace_commands["w1"]) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="a drive locked by Windows")
@pytest.mark.parametrize("error", [1117, 362, -2144272384])
def test_a_project_on_a_locked_drive_does_not_stop_the_list(
    service, tmp_path, monkeypatch, error
):
    import ntpath

    for name in ("here", "locked"):
        (tmp_path / name).mkdir()
        service.create_workspace(
            WorkspaceProfileCreate(id=name, name=name, path=tmp_path / name)
        )
    resolved = ntpath._getfinalpathname

    def locked(path):
        if str(path).endswith("locked"):
            raise OSError(22, "locked", str(path), error)
        return resolved(path)

    monkeypatch.setattr(ntpath, "_getfinalpathname", locked)

    paths = {item.id: item.path for item in service.list_workspaces()}
    assert paths["here"] == (tmp_path / "here").resolve()
    assert paths["locked"].name == "locked" and paths["locked"].is_absolute()
    assert service.get_workspace("locked").path == paths["locked"]
