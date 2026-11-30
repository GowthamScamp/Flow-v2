"""Settings v16 (kept access grants) and v17 (MCP servers, Work's apps):
the migration, the rows, their limits, and the defaults that keep computer
use, the browser and other programs' tools from being allowed by a mode."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.settings import store as store_module
from app.settings.models import (
    AccessGrantRecord,
    AppSettings,
    McpServerRecord,
    McpToolRecord,
    PermissionCapability,
    PermissionDecision,
    WorkspacePermissionMode,
    permission_preset,
)
from app.settings.store import SCHEMA_VERSION, SettingsStore, SettingsStoreError

PIN = "b" * 64


def _server(server_id: str, **values: object) -> McpServerRecord:
    data: dict[str, object] = {
        "id": server_id,
        "name": server_id.title(),
        "transport": "stdio",
        "command": "server.exe",
    }
    data.update(values)
    return McpServerRecord.model_validate(data)


# ---- the migration ----------------------------------------------------------------


def test_a_v15_database_gains_grants_and_servers_and_keeps_its_settings(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "settings.db"
    SettingsStore(db_path)
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("DROP TABLE access_grants")
        connection.execute("DROP TABLE mcp_servers")
        connection.execute("DELETE FROM settings_migrations WHERE version >= 16")
        connection.execute("PRAGMA user_version = 15")

    migrated = SettingsStore(db_path)

    assert SCHEMA_VERSION == 17
    assert migrated.schema_version == 17
    assert migrated.list_access_grants() == []
    assert migrated.list_mcp_servers() == []
    with closing(sqlite3.connect(db_path)) as connection:
        versions = {
            row[0]
            for row in connection.execute(
                "SELECT version FROM settings_migrations WHERE version >= 16"
            )
        }
    assert versions == {16, 17}


def test_works_apps_start_off_where_they_reach_the_users_machine(
    tmp_path: Path,
) -> None:
    settings = SettingsStore(tmp_path / "settings.db").get_settings()

    assert settings.apps.computer_use is False
    assert settings.apps.cloud_screenshots is False
    assert settings.apps.browser is True and settings.apps.mcp is True
    assert settings.desktop.stop_key == "Control+Alt+Shift+S"


def test_the_apps_settings_round_trip(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    settings = store.get_settings()
    settings.apps.computer_use = True
    settings.apps.mcp = False
    settings.desktop.stop_key = "Control+Shift+Q"

    store.save_settings(settings)

    again = SettingsStore(tmp_path / "settings.db").get_settings()
    assert again.apps.computer_use is True and again.apps.mcp is False
    assert again.desktop.stop_key == "Control+Shift+Q"


@pytest.mark.parametrize(
    "key", ["S", "Control+S", "Control+Alt+Shift+Super+S", "a+b+c"]
)
def test_a_stop_key_needs_two_or_three_modifiers_and_a_key(key: str) -> None:
    payload = AppSettings().model_dump()
    payload["desktop"]["stop_key"] = key

    with pytest.raises(ValidationError):
        AppSettings.model_validate(payload)


@pytest.mark.parametrize("mode", list(WorkspacePermissionMode))
@pytest.mark.parametrize(
    "capability",
    [
        PermissionCapability.COMPUTER_USE,
        PermissionCapability.BROWSER_AUTOMATION,
        PermissionCapability.MCP_SERVERS,
    ],
)
def test_no_mode_allows_the_users_apps_by_itself(
    mode: WorkspacePermissionMode, capability: PermissionCapability
) -> None:
    assert permission_preset(mode)[capability] is not PermissionDecision.ALLOW


# ---- access grants (v16) ----------------------------------------------------------


def test_a_kept_grant_changes_level_in_place_and_compares_without_case(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.keep_access_grant("folder", r"C:\Users\Me\Reports", "read", "Reports")
    [first] = store.list_access_grants()

    store.keep_access_grant("folder", r"c:\users\me\reports", "edit", "Reports")

    [again] = store.list_access_grants()
    assert again.id == first.id and again.level == "edit"
    assert store.forget_access_grant("folder", r"C:\USERS\ME\REPORTS")
    assert store.list_access_grants() == []
    assert not store.forget_access_grant("folder", r"C:\Users\Me\Reports")


def test_a_grant_level_must_fit_its_kind() -> None:
    with pytest.raises(ValidationError):
        AccessGrantRecord(kind="app", target="notepad.exe", level="edit")
    with pytest.raises(ValidationError):
        AccessGrantRecord(kind="folder", target="C:/x", level="act")
    with pytest.raises(ValidationError):
        AccessGrantRecord(kind="folder", target="C:/x\x00y", level="read")


def test_a_damaged_grant_row_is_left_out_so_the_agent_asks(tmp_path: Path) -> None:
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.keep_access_grant("app", "notepad.exe", "act", "Notepad")
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute(
            "INSERT INTO access_grants VALUES "
            "('bad', 'app', 'calc.exe', 'root', 'always', '', '2026-01-01T00:00:00')"
        )

    assert [g.target for g in store.list_access_grants()] == ["notepad.exe"]


def test_kept_grants_have_a_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store_module, "MAX_ACCESS_GRANTS", 2)
    store = SettingsStore(tmp_path / "settings.db")
    store.keep_access_grant("app", "a.exe", "look", "A")
    store.keep_access_grant("app", "b.exe", "look", "B")

    # Changing a kept one is not adding one.
    store.keep_access_grant("app", "b.exe", "act", "B")
    with pytest.raises(SettingsStoreError):
        store.keep_access_grant("app", "c.exe", "look", "C")


def test_a_grant_can_be_deleted_by_its_id(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    store.keep_access_grant("app", "notepad.exe", "act", "Notepad")
    [grant] = store.list_access_grants()

    assert store.delete_access_grant(grant.id)
    assert not store.delete_access_grant(grant.id)


# ---- MCP servers (v17) ------------------------------------------------------------


def test_servers_keep_the_order_they_were_added_in(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    for server_id in ("zeta", "alpha", "mid"):
        store.save_mcp_server(_server(server_id))

    store.save_mcp_server(_server("zeta", name="Zeta renamed"))

    servers = store.list_mcp_servers()
    assert [s.id for s in servers] == ["zeta", "alpha", "mid"]
    assert servers[0].name == "Zeta renamed"


def test_a_server_added_after_a_removal_goes_last(tmp_path: Path) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    for server_id in ("one", "two", "three"):
        store.save_mcp_server(_server(server_id))

    assert store.delete_mcp_server("one")
    store.save_mcp_server(_server("four"))

    assert [s.id for s in store.list_mcp_servers()] == ["two", "three", "four"]
    assert not store.delete_mcp_server("one")


def test_a_server_keeps_its_pinned_tools_and_secret_references(
    tmp_path: Path,
) -> None:
    store = SettingsStore(tmp_path / "settings.db")
    tool = McpToolRecord(name="search", pin=PIN, permission="always", read_only=True)
    store.save_mcp_server(
        _server(
            "mail",
            env={"MODE": "fast"},
            secret_env={"TOKEN": "keyring:abc"},
            tools=[tool],
            sending=True,
        )
    )

    [saved] = SettingsStore(tmp_path / "settings.db").list_mcp_servers()
    assert saved.tools == [tool]
    assert saved.secret_env == {"TOKEN": "keyring:abc"}
    assert saved.sending is True


def test_servers_have_a_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_module, "MAX_MCP_SERVERS", 2)
    store = SettingsStore(tmp_path / "settings.db")
    store.save_mcp_server(_server("one"))
    store.save_mcp_server(_server("two"))

    store.save_mcp_server(_server("two", name="Again"))
    with pytest.raises(SettingsStoreError):
        store.save_mcp_server(_server("three"))


def test_a_damaged_server_row_is_left_out(tmp_path: Path) -> None:
    db_path = tmp_path / "settings.db"
    store = SettingsStore(db_path)
    store.save_mcp_server(_server("good"))
    with closing(sqlite3.connect(db_path)) as connection, connection:
        connection.execute("INSERT INTO mcp_servers VALUES ('bad', 5, '{not json')")

    assert [s.id for s in store.list_mcp_servers()] == ["good"]


@pytest.mark.parametrize(
    "values",
    [
        {"transport": "stdio", "command": "  "},
        {"transport": "http", "url": "http://mcp.example.com"},
        {"transport": "http", "url": "ftp://mcp.example.com"},
        {"id": "Has Spaces"},
        {"env": {f"K{n}": "v" for n in range(65)}},
        {"tools": [{"name": "x", "pin": "not-a-hash"}]},
    ],
)
def test_a_server_record_is_checked_before_it_is_kept(
    values: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        _server("mail", **values)


def test_a_local_http_server_may_use_plain_http() -> None:
    server = _server("local", transport="http", command="", url="http://127.0.0.1:9/m")

    assert server.url == "http://127.0.0.1:9/m"
