"""Versioned SQLite persistence for non-secret application configuration."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from ..file_security import ensure_private_directory, ensure_private_file
from ..migrations import backup_before_upgrade, execute_statements
from ..operations.models import OperationRecord, OperationStatus
from .models import (
    AccessGrantRecord,
    AppSettings,
    McpServerRecord,
    ModelInfo,
    ProviderProfile,
    SearchProfile,
    WorkspaceProfile,
    utc_now,
)

SCHEMA_VERSION = 17

#: Grants a user keeps are a short list chosen one at a time. The cap keeps a
#: runaway caller from growing the table, which is read on every access decision.
MAX_ACCESS_GRANTS = 1_000
#: Servers are added one at a time by the user.
MAX_MCP_SERVERS = 100

#: Columns added in v7 for the Perplexica model overrides. `optimization_mode`
#: is non-nullable in the model, so existing rows need a value rather than NULL.
_SEARCH_PROFILE_V7_COLUMNS: tuple[tuple[str, str], ...] = (
    ("chat_provider", "chat_provider TEXT"),
    ("chat_model", "chat_model TEXT"),
    ("embedding_provider", "embedding_provider TEXT"),
    ("embedding_model", "embedding_model TEXT"),
    ("optimization_mode", "optimization_mode TEXT NOT NULL DEFAULT 'balanced'"),
)

#: v9: Perplexica can scope a search to academic or community corpora and take
#: framing for its answering model. Both were unreachable while the adapter
#: hardcoded ``["web"]`` and sent no instructions.
_SEARCH_PROFILE_V9_COLUMNS: tuple[tuple[str, str], ...] = (
    ("sources", "sources TEXT"),
    ("system_instructions", "system_instructions TEXT"),
)

#: v13 removed Perplexica (ADR-037), and with it every column above: no other
#: search service had models, corpora or answering instructions to configure.
_RETIRED_SEARCH_PROFILE_COLUMNS: tuple[str, ...] = tuple(
    column for column, _ in (*_SEARCH_PROFILE_V7_COLUMNS, *_SEARCH_PROFILE_V9_COLUMNS)
)


def _clear_retired_search_choice(conn: sqlite3.Connection) -> None:
    """Point research settings that named Perplexica back at no service."""

    row = conn.execute(
        "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
    ).fetchone()
    if row is None:
        return
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        return
    research = payload.get("research") if isinstance(payload, dict) else None
    if not isinstance(research, dict):
        return
    remaining = {
        str(item["id"])
        for item in conn.execute("SELECT id FROM search_profiles").fetchall()
    }
    changed = False
    if research.get("selected_search_profile_id") not in (None, *remaining):
        research["selected_search_profile_id"] = None
        changed = True
    if research.get("search_backend") == "perplexica":
        research["search_backend"] = "disabled"
        changed = True
    if changed:
        conn.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )


def _clear_retired_provider_choices(conn: sqlite3.Connection) -> None:
    """Forget settings that name a provider profile which is now archived.

    The selected provider, the compaction model and the research worker model
    are each a profile id in the settings payload; left pointing at an archived
    profile, the next save would be refused and a conversation would fail to
    start instead of asking for a model.
    """

    row = conn.execute(
        "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
    ).fetchone()
    if row is None:
        return
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        return
    if not isinstance(payload, dict):
        return
    active = {
        str(item["id"])
        for item in conn.execute(
            "SELECT id FROM provider_profiles WHERE archived = 0"
        ).fetchall()
    }
    changed = False
    if payload.get("selected_provider_id") not in (None, *active):
        payload["selected_provider_id"] = None
        changed = True
    for section, key in (
        ("agent", "compaction_provider_id"),
        ("research", "worker_provider_id"),
    ):
        values = payload.get(section)
        if isinstance(values, dict) and values.get(key) not in (None, *active):
            values[key] = None
            changed = True
    if changed:
        conn.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )


def _switch_off_saved_repo_map(conn: sqlite3.Connection) -> None:
    """Give an existing install the map's new default (ADR-054).

    The whole settings payload is saved, so a ``True`` here is almost always the
    old default written to disk and not a choice. It stays one click away in
    Settings.
    """

    row = conn.execute(
        "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
    ).fetchone()
    if row is None:
        return
    try:
        payload = json.loads(row["payload_json"])
    except (TypeError, ValueError):
        return
    graph = payload.get("code_graph") if isinstance(payload, dict) else None
    if isinstance(graph, dict) and graph.get("repo_map") is True:
        graph["repo_map"] = False
        conn.execute(
            "UPDATE app_settings SET payload_json = ? WHERE singleton_id = 1",
            (json.dumps(payload),),
        )


def _later_than(previous: str | None) -> datetime:
    """Now, or just after ``previous`` when the clock does not say so.

    The time of the last save is also the settings' revision: the window and
    ``SettingsService`` compare it to tell a current copy from an old one. Two
    saves in one tick of a coarse clock, or a clock set back, must not look
    like one revision or run backwards.
    """

    now = utc_now()
    try:
        last = datetime.fromisoformat(previous) if previous else None
    except ValueError:
        return now
    if last is None or last.tzinfo is None or last < now:
        return now
    return last + timedelta(microseconds=1)


def _without_invalid_fields(raw: str) -> AppSettings | None:
    """The settings with each field that no longer validates at its default.

    A setting written by a later beta, or a value a newer version narrowed,
    made the whole payload invalid. Every start then failed at the first
    request, with no screen to fix it from. None when nothing can be kept.
    """

    try:
        payload = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    for _ in range(200):
        try:
            return AppSettings.model_validate(payload)
        except ValidationError as error:
            if not _drop_first_invalid(
                payload, error.errors(include_input=False, include_url=False)[0]["loc"]
            ):
                return None
    return None


def _drop_first_invalid(
    payload: dict[str, object], path: tuple[int | str, ...]
) -> bool:
    """Remove the deepest part of ``path`` that exists. False when none does."""

    holder: object = payload
    found: tuple[dict[object, object], object] | None = None
    for step in path:
        # Anything but a named field (an item of a list, a union's branch) is
        # judged with the field it is in.
        if not isinstance(holder, dict) or step not in holder:
            break
        found = (holder, step)
        holder = holder[step]
    if found is None:
        return False
    del found[0][found[1]]
    return True


class SettingsStoreError(RuntimeError):
    pass


class SettingsNotFoundError(SettingsStoreError):
    pass


class SettingsConflictError(SettingsStoreError):
    pass


class SettingsStore:
    """Small synchronous store with one short-lived connection per operation.

    SQLite WAL mode plus a busy timeout permits REST handlers and agent sessions
    to read settings concurrently.  A process-local lock keeps related writes
    deterministic and makes this class safe to call through ``asyncio.to_thread``.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path).expanduser().resolve(strict=False)
        ensure_private_directory(self.path.parent)
        ensure_private_file(self.path)
        self._lock = threading.RLock()
        self._migrate()

    @property
    def schema_version(self) -> int:
        with self._connect() as conn:
            row = conn.execute("PRAGMA user_version").fetchone()
        return int(row[0])

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=5.0)
        try:
            ensure_private_file(self.path)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            with conn:
                yield conn
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self._lock, self._connect() as conn:
            current = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if current > SCHEMA_VERSION:
                raise SettingsStoreError(
                    f"settings database schema {current} is newer "
                    f"than supported {SCHEMA_VERSION}"
                )
            if current < SCHEMA_VERSION:
                backup_before_upgrade(conn, self.path, current)
            conn.execute("PRAGMA journal_mode = WAL")
            if current == SCHEMA_VERSION:
                return
            conn.execute("BEGIN IMMEDIATE")
            if current < 1:
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS settings_migrations (
                        version INTEGER PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS app_settings (
                        singleton_id INTEGER PRIMARY KEY CHECK (singleton_id = 1),
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS provider_profiles (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        kind TEXT NOT NULL,
                        base_url TEXT NOT NULL,
                        model TEXT NOT NULL,
                        secret_ref TEXT,
                        context_window INTEGER NOT NULL,
                        max_output_tokens INTEGER NOT NULL,
                        temperature REAL NOT NULL,
                        capabilities_json TEXT NOT NULL,
                        enabled INTEGER NOT NULL,
                        last_health TEXT NOT NULL,
                        last_error TEXT,
                        last_checked_at TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS workspace_profiles (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        path TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        permission_mode TEXT NOT NULL,
                        execution_profile TEXT NOT NULL,
                        trusted INTEGER NOT NULL,
                        research_enabled INTEGER NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_provider_profiles_enabled
                        ON provider_profiles(enabled, name);
                    CREATE INDEX IF NOT EXISTS idx_workspace_profiles_name
                        ON workspace_profiles(name);
                    """,
                )
                now = utc_now().isoformat()
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (1, now),
                )
                default_settings = AppSettings()
                conn.execute(
                    "INSERT OR IGNORE INTO "
                    "app_settings(singleton_id, "
                    "payload_json, updated_at) "
                    "VALUES (1, ?, ?)",
                    (
                        default_settings.model_dump_json(),
                        default_settings.updated_at.isoformat(),
                    ),
                )
                conn.execute("PRAGMA user_version = 1")
                current = 1
            if current < 2:
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS search_profiles (
                        id TEXT PRIMARY KEY,
                        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        kind TEXT NOT NULL,
                        base_url TEXT NOT NULL,
                        secret_ref TEXT,
                        max_results INTEGER NOT NULL,
                        timeout_seconds REAL NOT NULL,
                        chat_provider TEXT,
                        chat_model TEXT,
                        embedding_provider TEXT,
                        embedding_model TEXT,
                        optimization_mode TEXT NOT NULL DEFAULT 'balanced',
                        sources TEXT,
                        system_instructions TEXT,
                        enabled INTEGER NOT NULL,
                        last_health TEXT NOT NULL,
                        last_error TEXT,
                        last_checked_at TEXT,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_search_profiles_enabled
                        ON search_profiles(enabled, name);
                    """,
                )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (2, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 2")
                current = 2
            if current < 3:
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS background_operations (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        provider_id TEXT NOT NULL,
                        target TEXT NOT NULL,
                        status TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_background_operations_status
                        ON background_operations(status, updated_at DESC);
                    CREATE INDEX IF NOT EXISTS idx_background_operations_provider
                        ON background_operations(provider_id, updated_at DESC);
                    """,
                )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (3, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 3")
                current = 3
            if current < 4:
                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(provider_profiles)"
                    ).fetchall()
                }
                if "runtime_config_json" not in columns:
                    conn.execute(
                        "ALTER TABLE provider_profiles ADD "
                        "COLUMN runtime_config_json TEXT"
                    )
                if "archived" not in columns:
                    conn.execute(
                        "ALTER TABLE provider_profiles ADD "
                        "COLUMN archived INTEGER NOT NULL "
                        "DEFAULT 0"
                    )
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS credential_refs (
                        name TEXT PRIMARY KEY,
                        secret_ref TEXT NOT NULL,
                        updated_at TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_provider_profiles_active
                        ON provider_profiles(archived, enabled, name);
                    """,
                )
                # Older vLLM presets were stored as local OpenAI-compatible
                # profiles. Convert only profiles with an unambiguous vLLM
                # identity; every other unsupported provider is retained but
                # archived and disabled.
                conn.execute(
                    """
                    UPDATE provider_profiles
                    SET kind = 'vllm',
                        runtime_config_json = COALESCE(
                            runtime_config_json,
                            '{"mode":"external","served_model_name":""}'
                        ),
                        archived = 0
                    WHERE kind = 'local_openai_compatible'
                      AND (
                        lower(id) LIKE '%vllm%'
                        OR lower(name) LIKE '%vllm%'
                        OR base_url LIKE '%:8000/%'
                      )
                    """
                )
                conn.execute(
                    """
                    UPDATE provider_profiles
                    SET archived = 1, enabled = 0
                    WHERE kind NOT IN ('ollama', 'openrouter', 'vllm')
                    """
                )
                settings_row = conn.execute(
                    "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
                ).fetchone()
                if settings_row:
                    try:
                        payload = json.loads(settings_row["payload_json"])
                        selected = payload.get("selected_provider_id")
                        if selected:
                            archived = conn.execute(
                                "SELECT archived FROM provider_profiles WHERE id = ?",
                                (selected,),
                            ).fetchone()
                            if archived is None or bool(archived["archived"]):
                                payload["selected_provider_id"] = None
                        # Existing installations have already completed the old
                        # onboarding. Fresh databases retain the model default.
                        payload.setdefault("onboarding_completed", True)
                        conn.execute(
                            "UPDATE app_settings SET payload_json = ?, updated_at = ? "
                            "WHERE singleton_id = 1",
                            (json.dumps(payload), utc_now().isoformat()),
                        )
                    except (TypeError, ValueError):
                        logging.getLogger(__name__).debug(
                            "Handled failure in _migrate", exc_info=True
                        )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (4, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 4")
                current = 4
            if current < 5:
                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(workspace_profiles)"
                    ).fetchall()
                }
                if "permission_overrides_json" not in columns:
                    conn.execute(
                        "ALTER TABLE workspace_profiles "
                        "ADD COLUMN permission_overrides_json "
                        "TEXT NOT NULL DEFAULT '{}'"
                    )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (5, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 5")
                current = 5
            if current < 6:
                # v6 carried no DDL: it fences pre-Perplexica binaries away from
                # databases that may contain the new search-profile kinds
                # (perplexica/duckduckgo), Perplexica model-override fields, the
                # research fallback settings, and code-graph settings — an old
                # binary would crash inside StrictModel validation instead of
                # failing with the clear "newer than supported" error above.
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (6, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 6")
                current = 6
            if current < 7:
                # Two things ride this version.
                #
                # The columns: v6 fenced the Perplexica override fields off but
                # never created any, so every override was accepted, echoed back
                # once, and silently dropped on the next read. Adding them lets
                # `SELECT *` pick them up.
                #
                # The fence: AppearanceSettings also gained `theme_family` and
                # `accent`, which live in the JSON settings payload. A v6 binary
                # would hit those unknown keys inside StrictModel and crash
                # rather than failing with the clear "newer than supported"
                # error raised above.
                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(search_profiles)"
                    ).fetchall()
                }
                for column, ddl in _SEARCH_PROFILE_V7_COLUMNS:
                    if column not in columns:
                        conn.execute(f"ALTER TABLE search_profiles ADD COLUMN {ddl}")
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (7, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 7")
                current = 7
            if current < 8:
                # Repair, not schema. ProviderCapabilities is documented as
                # tri-state, but from_names() used to collapse "the provider told
                # us nothing" into tool_calling=false. Older Ollama daemons omit
                # `capabilities` from /api/show entirely, so a single Test wrote
                # false onto the profile, and OllamaClient.stream() then refused
                # every tool call with a message claiming the model lacks tool
                # support. The code no longer produces that value; this resets
                # the ones already written so the next inspection re-derives it.
                #
                # Scoped to Ollama, and only where `raw` is empty -- that is the
                # exact signature of the collapse. A profile whose provider did
                # send a capability list without "tools" is legitimately false
                # and must be left alone.
                for row in conn.execute(
                    "SELECT id, capabilities_json FROM "
                    "provider_profiles WHERE kind = 'ollama'"
                ).fetchall():
                    try:
                        capabilities = json.loads(row["capabilities_json"])
                    except (TypeError, ValueError):
                        continue
                    if not isinstance(capabilities, dict):
                        continue
                    if capabilities.get("tool_calling") is not False:
                        continue
                    if capabilities.get("raw"):
                        continue
                    capabilities["tool_calling"] = None
                    conn.execute(
                        (
                            "UPDATE provider_profiles SET "
                            "capabilities_json = ? WHERE id = ?"
                        ),
                        (json.dumps(capabilities), row["id"]),
                    )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (8, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 8")
                current = 8
            if current < 9:
                columns = {
                    row["name"]
                    for row in conn.execute(
                        "PRAGMA table_info(search_profiles)"
                    ).fetchall()
                }
                for column, ddl in _SEARCH_PROFILE_V9_COLUMNS:
                    if column not in columns:
                        conn.execute(f"ALTER TABLE search_profiles ADD COLUMN {ddl}")
                # Left NULL rather than backfilled with '["web"]': the row
                # reader maps a missing value to the model default, so one
                # representation of "unset" is enough and existing profiles keep
                # behaving exactly as they did.
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (9, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 9")
                current = 9
            if current < 10:
                # Semantic memory gained an embedded backend and defaults to it,
                # so a new install works with no Qdrant server. Applying that
                # default to an install that already *has* one would point it at
                # an empty local store and look exactly like amnesia, so an
                # enabled install is pinned to "server" -- which is what it was.
                #
                # A disabled install has nothing stored to strand and takes the
                # new default, which is what makes enabling it afterwards work
                # with no setup.
                row = conn.execute(
                    "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
                ).fetchone()
                if row is not None:
                    try:
                        payload = json.loads(row["payload_json"])
                    except (TypeError, ValueError):
                        payload = None
                    if isinstance(payload, dict):
                        memory = payload.get("memory")
                        if isinstance(memory, dict) and "backend" not in memory:
                            memory["backend"] = (
                                "server" if memory.get("enabled") else "local"
                            )
                            conn.execute(
                                (
                                    "UPDATE app_settings SET payload_json = "
                                    "? WHERE singleton_id = 1"
                                ),
                                (json.dumps(payload),),
                            )
                conn.execute(
                    (
                        "INSERT OR REPLACE INTO "
                        "settings_migrations(version, "
                        "applied_at) VALUES (?, ?)"
                    ),
                    (10, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 10")
                current = 10
            if current < 11:
                columns = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(provider_profiles)")
                }
                if "reasoning_json" not in columns:
                    conn.execute(
                        "ALTER TABLE provider_profiles ADD COLUMN reasoning_json TEXT"
                    )
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS provider_models (
                        provider_id TEXT NOT NULL
                            REFERENCES provider_profiles(id) ON DELETE CASCADE,
                        base_url TEXT NOT NULL,
                        model_id TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        updated_at TEXT NOT NULL,
                        PRIMARY KEY(provider_id, base_url, model_id)
                    )
                """)
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (11, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 11")
                current = 11
            if current < 12:
                # Two model providers remain, Ollama and OpenRouter (ADR-035).
                # Profiles of any other kind are archived rather than deleted,
                # as v4 did: the conversations that used them still open and
                # ask to be rebound. The vLLM runtime settings go with vLLM.
                conn.execute(
                    "UPDATE provider_profiles SET archived = 1, enabled = 0 "
                    "WHERE kind NOT IN ('ollama', 'openrouter')"
                )
                columns = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(provider_profiles)")
                }
                if "runtime_config_json" in columns:
                    conn.execute(
                        "ALTER TABLE provider_profiles DROP COLUMN runtime_config_json"
                    )
                _clear_retired_provider_choices(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (12, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 12")
                current = 12
            if current < 13:
                # Perplexica is gone (ADR-037). Its profiles hold no API key --
                # Perplexica kept its own provider credentials -- so they are
                # deleted rather than archived, with the columns only it used.
                conn.execute("DELETE FROM search_profiles WHERE kind = 'perplexica'")
                columns = {
                    row["name"]
                    for row in conn.execute("PRAGMA table_info(search_profiles)")
                }
                for column in _RETIRED_SEARCH_PROFILE_COLUMNS:
                    if column in columns:
                        conn.execute(
                            f"ALTER TABLE search_profiles DROP COLUMN {column}"
                        )
                _clear_retired_search_choice(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (13, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 13")
                current = 13
            if current < 14:
                # No DDL: a fence, as v6 was. The settings payload gained
                # `local_models` (ADR-036), which an older binary's strict
                # model would reject at load instead of failing with the clear
                # "newer than supported" error.
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (14, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 14")
                current = 14
            if current < 15:
                _switch_off_saved_repo_map(conn)
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (15, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 15")
                current = 15
            if current < 16:
                # Access (PLAN D3, D8): the folders and apps the user chose to keep
                # granted. Grants for one chat or one task live in memory and never
                # reach this table. A folder's path compares without case, as
                # Windows does, so one folder cannot hold two grants.
                #
                # This is also a fence, as v6 and v14 were: the permission defaults
                # in the settings payload gained `computer_use`, which a v15
                # binary's strict model would reject at load instead of failing
                # with the clear "newer than supported" error.
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS access_grants (
                        id TEXT PRIMARY KEY,
                        kind TEXT NOT NULL,
                        target TEXT NOT NULL COLLATE NOCASE,
                        level TEXT NOT NULL,
                        scope TEXT NOT NULL,
                        display_name TEXT NOT NULL DEFAULT '',
                        created_at TEXT NOT NULL,
                        UNIQUE(kind, target)
                    );
                    """,
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (16, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 16")
                current = 16
            if current < 17:
                # MCP servers (3.0, PLAN §5): each server the user added, with its
                # tools pinned as they were approved. A fence too: the settings
                # payload gained `apps`, which a v16 binary would reject.
                execute_statements(
                    conn,
                    """
                    CREATE TABLE IF NOT EXISTS mcp_servers (
                        id TEXT PRIMARY KEY,
                        position INTEGER NOT NULL,
                        record TEXT NOT NULL
                    );
                    """,
                )
                conn.execute(
                    "INSERT OR REPLACE INTO settings_migrations VALUES (?, ?)",
                    (17, utc_now().isoformat()),
                )
                conn.execute("PRAGMA user_version = 17")

    # -- global application settings -------------------------------------

    def get_settings(self) -> AppSettings:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM app_settings WHERE singleton_id = 1"
            ).fetchone()
        if row is None:
            raise SettingsStoreError("settings singleton is missing")
        try:
            return AppSettings.model_validate_json(row["payload_json"])
        except Exception as exc:
            repaired = self._repair_settings(row["payload_json"], exc)
            if repaired is None:
                raise SettingsStoreError(
                    "stored application settings are invalid"
                ) from exc
            return repaired

    def _repair_settings(self, raw: str, error: Exception) -> AppSettings | None:
        """Save the settings that are still valid, after a copy of all of them."""

        repaired = _without_invalid_fields(raw)
        if repaired is None:
            return None
        directory = ensure_private_directory(self.path.parent / "backups")
        stamp = utc_now().strftime("%Y%m%dT%H%M%S%fZ")
        copy = directory / f"{self.path.stem}-invalid-{stamp}.json"
        copy.write_text(raw, encoding="utf-8", newline="\n")
        ensure_private_file(copy)
        problems = (
            ", ".join(
                ".".join(str(part) for part in item["loc"])
                for item in error.errors(include_input=False, include_url=False)[:20]
            )
            if isinstance(error, ValidationError)
            else type(error).__name__
        )
        logging.getLogger(__name__).warning(
            "Some saved settings were not valid and are back at their defaults (%s). "
            "The previous settings are in %s",
            problems,
            copy,
        )
        return self.save_settings(repaired)

    def save_settings(self, settings: AppSettings) -> AppSettings:
        saved = AppSettings.model_validate(settings.model_dump())
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT updated_at FROM app_settings WHERE singleton_id = 1"
            ).fetchone()
            saved.updated_at = _later_than(row["updated_at"] if row else None)
            conn.execute(
                (
                    "UPDATE app_settings SET payload_json = "
                    "?, updated_at = ? WHERE singleton_id = 1"
                ),
                (saved.model_dump_json(), saved.updated_at.isoformat()),
            )
        return saved

    # -- providers -------------------------------------------------------

    def list_providers(self, *, enabled_only: bool = False) -> list[ProviderProfile]:
        sql = "SELECT * FROM provider_profiles WHERE archived = 0"
        params: tuple[object, ...] = ()
        if enabled_only:
            sql += " AND enabled = ?"
            params = (1,)
        sql += " ORDER BY name COLLATE NOCASE, id"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._provider_from_row(row) for row in rows]

    def get_provider(self, provider_id: str) -> ProviderProfile:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM provider_profiles WHERE id = ?", (provider_id,)
            ).fetchone()
        if row is None:
            raise SettingsNotFoundError(
                f"provider profile '{provider_id}' was not found"
            )
        return self._provider_from_row(row)

    def save_provider(
        self, profile: ProviderProfile, *, expected_updated_at: datetime | None = None
    ) -> ProviderProfile:
        saved = ProviderProfile.model_validate(profile.model_dump())
        saved.updated_at = utc_now()
        values = (
            saved.id,
            saved.name,
            saved.kind.value,
            saved.base_url,
            saved.model,
            saved.secret_ref,
            saved.context_window,
            saved.max_output_tokens,
            saved.temperature,
            saved.capabilities.model_dump_json(),
            saved.reasoning.model_dump_json() if saved.reasoning else None,
            int(saved.enabled),
            int(saved.archived),
            saved.last_health.value,
            saved.last_error,
            saved.last_checked_at.isoformat() if saved.last_checked_at else None,
            saved.created_at.isoformat(),
            saved.updated_at.isoformat(),
        )
        try:
            with self._lock, self._connect() as conn:
                if expected_updated_at is not None:
                    conn.execute("BEGIN IMMEDIATE")
                    previous = conn.execute(
                        "SELECT updated_at FROM provider_profiles WHERE id=?",
                        (saved.id,),
                    ).fetchone()
                    if (
                        previous is None
                        or previous["updated_at"] != expected_updated_at.isoformat()
                    ):
                        raise SettingsConflictError(
                            "provider changed during model discovery"
                        )
                conn.execute(
                    (
                        "\n"
                        "                    INSERT INTO provider_profiles(\n"
                        "                        id, name, kind, base_url, "
                        "model, secret_ref,\n"
                        "                        context_window, "
                        "max_output_tokens, temperature,\n"
                        "                        capabilities_json, reasoning_json, "
                        "enabled, archived, last_health, "
                        "last_error,\n"
                        "                        last_checked_at, created_at, "
                        "updated_at\n"
                        "                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, ?, ?, ?, ?, ?, ?, ?, ?, ?)\n"
                        "                    ON CONFLICT(id) DO UPDATE SET\n"
                        "                        name=excluded.name,\n"
                        "                        kind=excluded.kind,\n"
                        "                        base_url=excluded.base_url,\n"
                        "                        model=excluded.model,\n"
                        "                        "
                        "secret_ref=excluded.secret_ref,\n"
                        "                        "
                        "context_window=excluded.context_window,\n"
                        "                        "
                        "max_output_tokens=excluded.max_output_tokens,\n"
                        "                        "
                        "temperature=excluded.temperature,\n"
                        "                        "
                        "capabilities_json=excluded.capabilities_json,\n"
                        "reasoning_json=excluded.reasoning_json,\n"
                        "                        enabled=excluded.enabled,\n"
                        "                        archived=excluded.archived,\n"
                        "                        "
                        "last_health=excluded.last_health,\n"
                        "                        "
                        "last_error=excluded.last_error,\n"
                        "                        "
                        "last_checked_at=excluded.last_checked_at,\n"
                        "                        updated_at=excluded.updated_at\n"
                        "                    "
                    ),
                    values,
                )
        except sqlite3.IntegrityError as exc:
            raise SettingsConflictError(
                f"provider name '{saved.name}' is already in use"
            ) from exc
        return saved

    def delete_provider(self, provider_id: str) -> ProviderProfile:
        profile = self.get_provider(provider_id)
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM provider_profiles WHERE id = ?", (provider_id,))
        return profile

    def retired_provider_secrets(
        self, active_kinds: Iterable[str]
    ) -> list[tuple[str, str]]:
        """(profile id, credential reference) of archived profiles of retired kinds."""

        kinds = sorted(active_kinds)
        marks = ", ".join("?" for _ in kinds)
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, secret_ref FROM provider_profiles WHERE archived = 1 "
                f"AND secret_ref IS NOT NULL AND kind NOT IN ({marks})",
                kinds,
            ).fetchall()
        return [(str(row["id"]), str(row["secret_ref"])) for row in rows]

    def clear_provider_secret(self, provider_id: str) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE provider_profiles SET secret_ref = NULL WHERE id = ?",
                (provider_id,),
            )

    def save_models(
        self, provider_id: str, base_url: str, models: list[ModelInfo]
    ) -> None:
        """Persist bounded metadata, never raw responses or transport credentials."""
        if len(models) > 10_000:
            raise SettingsStoreError("model catalog exceeds the storage limit")
        values = []
        total = 0
        for model in models:
            safe = model.model_copy(update={"details": {}})
            payload = safe.model_dump_json()
            if len(payload.encode("utf-8")) > 16_384:
                raise SettingsStoreError("model metadata exceeds the storage limit")
            total += len(payload.encode("utf-8"))
            if total > 8_000_000:
                raise SettingsStoreError("model catalog exceeds the storage limit")
            values.append(
                (provider_id, base_url, model.id, payload, utc_now().isoformat())
            )
        with self._lock, self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO provider_models VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(provider_id, base_url, model_id) DO UPDATE SET
                    payload_json=excluded.payload_json, updated_at=excluded.updated_at
            """,
                values,
            )

            conn.execute(
                """
                DELETE FROM provider_models WHERE provider_id=? AND rowid NOT IN (
                    SELECT rowid FROM provider_models WHERE provider_id=?
                    ORDER BY updated_at DESC LIMIT 10000
                )
            """,
                (provider_id, provider_id),
            )

    def get_model(
        self, provider_id: str, base_url: str, model_id: str
    ) -> ModelInfo | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT payload_json FROM provider_models
                WHERE provider_id=? AND base_url=? AND model_id=?
            """,
                (provider_id, base_url, model_id),
            ).fetchone()
        return ModelInfo.model_validate_json(row["payload_json"]) if row else None

    # -- opaque non-provider credential references ----------------------

    def get_credential_ref(self, name: str) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT secret_ref FROM credential_refs WHERE name = ?", (name,)
            ).fetchone()
        return str(row["secret_ref"]) if row else None

    def set_credential_ref(self, name: str, secret_ref: str | None) -> None:
        with self._lock, self._connect() as conn:
            if secret_ref is None:
                conn.execute("DELETE FROM credential_refs WHERE name = ?", (name,))
            else:
                conn.execute(
                    """
                    INSERT INTO credential_refs(name, secret_ref, updated_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(name) DO UPDATE SET
                        secret_ref=excluded.secret_ref,
                        updated_at=excluded.updated_at
                    """,
                    (name, secret_ref, utc_now().isoformat()),
                )

    # -- background operations -----------------------------------------

    def save_operation(self, operation: OperationRecord) -> OperationRecord:
        saved = OperationRecord.model_validate(operation.model_dump())
        saved.updated_at = utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO background_operations(
                    id, kind, provider_id, target, status, payload_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    status=excluded.status,
                    payload_json=excluded.payload_json,
                    updated_at=excluded.updated_at
                """,
                (
                    saved.id,
                    saved.kind.value,
                    saved.provider_id,
                    saved.target,
                    saved.status.value,
                    saved.model_dump_json(),
                    saved.created_at.isoformat(),
                    saved.updated_at.isoformat(),
                ),
            )
        return saved

    def get_operation(self, operation_id: str) -> OperationRecord:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM background_operations WHERE id = ?",
                (operation_id,),
            ).fetchone()
        if row is None:
            raise SettingsNotFoundError(f"operation '{operation_id}' was not found")
        try:
            return OperationRecord.model_validate_json(row["payload_json"])
        except Exception as exc:
            raise SettingsStoreError("stored operation is invalid") from exc

    def list_operations(
        self,
        *,
        provider_id: str | None = None,
        active_only: bool = False,
        limit: int = 100,
    ) -> list[OperationRecord]:
        clauses: list[str] = []
        params: list[object] = []
        if provider_id is not None:
            clauses.append("provider_id = ?")
            params.append(provider_id)
        if active_only:
            clauses.append("status IN (?, ?)")
            params.extend([OperationStatus.QUEUED.value, OperationStatus.RUNNING.value])
        sql = "SELECT payload_json FROM background_operations"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY updated_at DESC LIMIT ?"
        params.append(max(1, min(limit, 1_000)))
        with self._connect() as conn:
            rows = conn.execute(sql, tuple(params)).fetchall()
        operations: list[OperationRecord] = []
        for row in rows:
            try:
                operations.append(
                    OperationRecord.model_validate_json(row["payload_json"])
                )
            except Exception as exc:
                raise SettingsStoreError("stored operation is invalid") from exc
        return operations

    def interrupt_active_operations(self) -> int:
        operations = self.list_operations(active_only=True, limit=1_000)
        now = utc_now()
        for operation in operations:
            operation.status = OperationStatus.INTERRUPTED
            operation.message = "Interrupted because Flow restarted."
            operation.error = (
                "The operation did not finish before the previous process exited."
            )
            operation.finished_at = now
            self.save_operation(operation)
        return len(operations)

    # -- search providers -----------------------------------------------

    def list_search_profiles(
        self, *, enabled_only: bool = False
    ) -> list[SearchProfile]:
        sql = "SELECT * FROM search_profiles"
        params: tuple[object, ...] = ()
        if enabled_only:
            sql += " WHERE enabled = ?"
            params = (1,)
        sql += " ORDER BY name COLLATE NOCASE, id"
        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [self._search_profile_from_row(row) for row in rows]

    def get_search_profile(self, profile_id: str) -> SearchProfile:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM search_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if row is None:
            raise SettingsNotFoundError(f"search profile '{profile_id}' was not found")
        return self._search_profile_from_row(row)

    def save_search_profile(self, profile: SearchProfile) -> SearchProfile:
        saved = SearchProfile.model_validate(profile.model_dump())
        saved.updated_at = utc_now()
        values = (
            saved.id,
            saved.name,
            saved.kind.value,
            saved.base_url,
            saved.secret_ref,
            saved.max_results,
            saved.timeout_seconds,
            int(saved.enabled),
            saved.last_health.value,
            saved.last_error,
            saved.last_checked_at.isoformat() if saved.last_checked_at else None,
            saved.created_at.isoformat(),
            saved.updated_at.isoformat(),
        )
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    (
                        "\n"
                        "                    INSERT INTO search_profiles(\n"
                        "                        id, name, kind, base_url, "
                        "secret_ref, max_results,\n"
                        "                        timeout_seconds, "
                        "enabled, last_health, "
                        "last_error,\n"
                        "                        last_checked_at, created_at, "
                        "updated_at\n"
                        "                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, "
                        "?, ?, ?, ?, ?)\n"
                        "                    ON CONFLICT(id) DO UPDATE SET\n"
                        "                        name=excluded.name,\n"
                        "                        kind=excluded.kind,\n"
                        "                        base_url=excluded.base_url,\n"
                        "                        "
                        "secret_ref=excluded.secret_ref,\n"
                        "                        "
                        "max_results=excluded.max_results,\n"
                        "                        "
                        "timeout_seconds=excluded.timeout_seconds,\n"
                        "                        enabled=excluded.enabled,\n"
                        "                        "
                        "last_health=excluded.last_health,\n"
                        "                        "
                        "last_error=excluded.last_error,\n"
                        "                        "
                        "last_checked_at=excluded.last_checked_at,\n"
                        "                        updated_at=excluded.updated_at\n"
                        "                    "
                    ),
                    values,
                )
        except sqlite3.IntegrityError as exc:
            raise SettingsConflictError(
                f"search profile name '{saved.name}' is already in use"
            ) from exc
        return saved

    def delete_search_profile(self, profile_id: str) -> SearchProfile:
        profile = self.get_search_profile(profile_id)
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM search_profiles WHERE id = ?", (profile_id,))
        return profile

    # -- workspaces ------------------------------------------------------

    def list_workspaces(self) -> list[WorkspaceProfile]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM workspace_profiles ORDER BY name COLLATE NOCASE, id"
            ).fetchall()
        return [self._workspace_from_row(row) for row in rows]

    def get_workspace(self, workspace_id: str) -> WorkspaceProfile:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM workspace_profiles WHERE id = ?", (workspace_id,)
            ).fetchone()
        if row is None:
            raise SettingsNotFoundError(
                f"workspace profile '{workspace_id}' was not found"
            )
        return self._workspace_from_row(row)

    def save_workspace(self, profile: WorkspaceProfile) -> WorkspaceProfile:
        saved = WorkspaceProfile.model_validate(profile.model_dump())
        saved.updated_at = utc_now()
        values = (
            saved.id,
            saved.name,
            str(saved.path),
            saved.permission_mode.value,
            saved.execution_profile.value,
            int(saved.trusted),
            int(saved.research_enabled),
            json.dumps(
                {
                    capability.value: decision.value
                    for capability, decision in saved.permission_overrides.items()
                }
            ),
            saved.created_at.isoformat(),
            saved.updated_at.isoformat(),
        )
        try:
            with self._lock, self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO workspace_profiles(
                        id, name, path, permission_mode, execution_profile,
                        trusted, research_enabled, permission_overrides_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        name=excluded.name,
                        path=excluded.path,
                        permission_mode=excluded.permission_mode,
                        execution_profile=excluded.execution_profile,
                        trusted=excluded.trusted,
                        research_enabled=excluded.research_enabled,
                        permission_overrides_json=excluded.permission_overrides_json,
                        updated_at=excluded.updated_at
                    """,
                    values,
                )
        except sqlite3.IntegrityError as exc:
            raise SettingsConflictError(
                f"workspace name or path is already registered: '{saved.name}'"
            ) from exc
        return saved

    def delete_workspace(self, workspace_id: str) -> WorkspaceProfile:
        profile = self.get_workspace(workspace_id)
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM workspace_profiles WHERE id = ?", (workspace_id,))
        return profile

    # -- access grants (v16) ---------------------------------------------
    #
    # Only the rows. What may be granted, and what a grant allows, is decided in
    # app/access/, which is the only intended caller.

    def list_access_grants(self) -> list[AccessGrantRecord]:
        """Every kept grant. A row that no longer validates is left out.

        Leaving it out fails closed: the folder or app is treated as not granted,
        and the agent asks, instead of one damaged row stopping every decision.
        """

        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM access_grants ORDER BY kind, target COLLATE NOCASE, id"
            ).fetchall()
        records: list[AccessGrantRecord] = []
        for row in rows:
            try:
                records.append(AccessGrantRecord.model_validate(dict(row)))
            except Exception:
                logging.getLogger(__name__).warning(
                    "Ignored an invalid stored access grant (id %s)", row["id"]
                )
        return records

    def save_access_grant(self, record: AccessGrantRecord) -> AccessGrantRecord:
        """Keep a grant, replacing the level of one already kept for its target.

        A target keeps its first id, so a list in Settings does not reshuffle
        when a level changes.
        """

        saved = AccessGrantRecord.model_validate(record.model_dump())
        try:
            with self._lock, self._connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                existing = conn.execute(
                    "SELECT id FROM access_grants WHERE kind = ? AND target = ?",
                    (saved.kind, saved.target),
                ).fetchone()
                if existing is None:
                    count = conn.execute(
                        "SELECT COUNT(*) FROM access_grants"
                    ).fetchone()[0]
                    if int(count) >= MAX_ACCESS_GRANTS:
                        raise SettingsStoreError(
                            f"at most {MAX_ACCESS_GRANTS} access grants can be kept"
                        )
                conn.execute(
                    """
                    INSERT INTO access_grants(
                        id, kind, target, level, scope, display_name, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(kind, target) DO UPDATE SET
                        target=excluded.target,
                        level=excluded.level,
                        scope=excluded.scope,
                        display_name=excluded.display_name,
                        created_at=excluded.created_at
                    """,
                    (
                        saved.id,
                        saved.kind,
                        saved.target,
                        saved.level,
                        saved.scope,
                        saved.display_name,
                        saved.created_at.isoformat(),
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM access_grants WHERE kind = ? AND target = ?",
                    (saved.kind, saved.target),
                ).fetchone()
        except sqlite3.IntegrityError as exc:
            raise SettingsConflictError(
                f"access grant id '{saved.id}' is already in use"
            ) from exc
        return AccessGrantRecord.model_validate(dict(row))

    def delete_access_grant(self, grant_id: str) -> bool:
        """Forget one kept grant. False when there was none with that id."""

        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM access_grants WHERE id = ?", (grant_id,))
        return cursor.rowcount > 0

    def keep_access_grant(
        self, kind: Literal["folder", "app"], target: str, level: str, display_name: str
    ) -> None:
        """Keep an "always" grant for a target (app/access/grants.py)."""

        self.save_access_grant(
            AccessGrantRecord.model_validate(
                {
                    "kind": kind,
                    "target": target,
                    "level": level,
                    "display_name": display_name[:200],
                }
            )
        )

    def forget_access_grant(self, kind: Literal["folder", "app"], target: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute(
                "DELETE FROM access_grants WHERE kind = ? AND target = ?",
                (kind, target),
            )
        return cursor.rowcount > 0

    # -- MCP servers (v17) -----------------------------------------------
    #
    # Each row is one server the user added, with its tools as they were when
    # it was added or last reviewed (app/mcp/catalog.py pins them).

    def list_mcp_servers(self) -> list[McpServerRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT record FROM mcp_servers ORDER BY position, id"
            ).fetchall()
        servers: list[McpServerRecord] = []
        for row in rows:
            try:
                servers.append(McpServerRecord.model_validate_json(row["record"]))
            except ValueError:
                logging.getLogger(__name__).warning("Ignored an invalid MCP server row")
        return servers

    def save_mcp_server(self, record: McpServerRecord) -> McpServerRecord:
        saved = McpServerRecord.model_validate(
            {**record.model_dump(), "updated_at": utc_now()}
        )
        with self._lock, self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT position FROM mcp_servers WHERE id = ?", (saved.id,)
            ).fetchone()
            if existing is None:
                count, last = conn.execute(
                    "SELECT COUNT(*), MAX(position) FROM mcp_servers"
                ).fetchone()
                if int(count) >= MAX_MCP_SERVERS:
                    raise SettingsStoreError(
                        f"at most {MAX_MCP_SERVERS} MCP servers can be added"
                    )
                # After the last one, not at the count: a removal leaves a gap,
                # and the count would then tie with the last server.
                position = int(last) + 1 if last is not None else 0
            else:
                position = int(existing["position"])
            conn.execute(
                "INSERT INTO mcp_servers(id, position, record) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET record = excluded.record",
                (saved.id, position, saved.model_dump_json()),
            )
        return saved

    def delete_mcp_server(self, server_id: str) -> bool:
        with self._lock, self._connect() as conn:
            cursor = conn.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
        return cursor.rowcount > 0

    @staticmethod
    def _provider_from_row(row: sqlite3.Row) -> ProviderProfile:
        try:
            return ProviderProfile.model_validate(
                {
                    "id": row["id"],
                    "name": row["name"],
                    "kind": row["kind"],
                    "base_url": row["base_url"],
                    "model": row["model"],
                    "secret_ref": row["secret_ref"],
                    "context_window": row["context_window"],
                    "max_output_tokens": row["max_output_tokens"],
                    "temperature": row["temperature"],
                    "capabilities": json.loads(row["capabilities_json"]),
                    "reasoning": json.loads(row["reasoning_json"])
                    if row["reasoning_json"]
                    else None,
                    "enabled": bool(row["enabled"]),
                    "archived": bool(row["archived"]),
                    "last_health": row["last_health"],
                    "last_error": row["last_error"],
                    "last_checked_at": row["last_checked_at"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
            )
        except Exception as exc:
            raise SettingsStoreError(
                f"stored provider profile '{row['id']}' is invalid"
            ) from exc

    @staticmethod
    def _workspace_from_row(row: sqlite3.Row) -> WorkspaceProfile:
        try:
            data = dict(row)
            raw_overrides = data.pop("permission_overrides_json", "{}")
            data["permission_overrides"] = json.loads(raw_overrides or "{}")
            return WorkspaceProfile.model_validate(data)
        except Exception as exc:
            raise SettingsStoreError(
                f"stored workspace profile '{row['id']}' is invalid"
            ) from exc

    @staticmethod
    def _search_profile_from_row(row: sqlite3.Row) -> SearchProfile:
        try:
            return SearchProfile.model_validate(dict(row))
        except Exception as exc:
            raise SettingsStoreError(
                f"stored search profile '{row['id']}' is invalid"
            ) from exc


__all__ = [
    "SCHEMA_VERSION",
    "SettingsConflictError",
    "SettingsNotFoundError",
    "SettingsStore",
    "SettingsStoreError",
]
