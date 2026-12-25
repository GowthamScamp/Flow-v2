"""Bounded, redacted support bundle; never export databases or transcripts."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import platform
import sqlite3
import zipfile
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from . import config as config_module
from .audit import redact_sensitive
from .logging_setup import REQUEST_LOGGERS, without_queries
from .memory.db import SessionStore
from .settings import AppSettings, SettingsService

MAX_LOG_FILE_BYTES = 2 * 1024 * 1024
MAX_BUNDLE_BYTES = 20 * 1024 * 1024
#: How the lines that tell what was searched for or read begin, in backend.log and
#: copied into desktop.log: one for every request, and one for a site whose rules
#: for robots could not be had.
_TELLING_LINES = (
    *(f'"logger": "{name}' for name in REQUEST_LOGGERS),
    '"message": "robots.txt unavailable for ',
)


def _versions() -> dict[str, str]:
    result = {
        "application": "3.0.0-beta.1",
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
    }
    for name in ("fastapi", "uvicorn", "pydantic", "httpx"):
        try:
            result[name] = version(name)
        except PackageNotFoundError:
            result[name] = "unavailable"
    return result


def _log_text(path: Path, data_dir: Path) -> str | None:
    try:
        # Only fixed app-data log names are eligible, including rotated logs.
        if path.is_symlink() or not path.resolve().is_relative_to(data_dir.resolve()):
            return None
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - MAX_LOG_FILE_BYTES))
            if size > MAX_LOG_FILE_BYTES:
                # Discard the partial first line so a clipped secret prefix
                # cannot bypass token detection. Oversized lines are omitted.
                handle.readline(MAX_LOG_FILE_BYTES + 1)
            content = handle.read(MAX_LOG_FILE_BYTES)
        decoded = content.decode("utf-8", errors="replace")
        safe_lines = []
        for line in decoded.splitlines():
            # Only earlier versions wrote these, and they stay until the logs rotate.
            if any(mark in line for mark in _TELLING_LINES):
                continue
            if '"logger": "uvicorn' in line:
                line = without_queries(line)
            try:
                record = json.loads(line)
            except (json.JSONDecodeError, RecursionError):
                # Native/legacy logs are plain text; retain their safe text.
                safe_lines.append(str(redact_sensitive(line, limit=MAX_LOG_FILE_BYTES)))
            else:
                # Redacting raw JSON assignments can remove quote delimiters.
                # Preserve the structure by redacting its decoded fields.
                safe_lines.append(
                    json.dumps(
                        redact_sensitive(record, limit=MAX_LOG_FILE_BYTES),
                        ensure_ascii=False,
                    )
                )
        return "\n".join(safe_lines) + ("\n" if decoded.endswith(("\n", "\r")) else "")
    except FileNotFoundError:
        return None
    except OSError:
        logging.getLogger(__name__).warning("Diagnostic log unavailable", exc_info=True)
        return "[log unavailable]"


def _archive(
    data_dir: Path, documents: dict[str, object], desktop_log: Path | None = None
) -> bytes:
    output = io.BytesIO()
    expanded_bytes = 0
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in documents.items():
            archive.writestr(
                name,
                json.dumps(
                    redact_sensitive(value),
                    ensure_ascii=False,
                    indent=2,
                    default=lambda item: type(item).__name__,
                ),
            )
        for directory, basename, backups, allowed_dir in (
            (data_dir / "logs", "backend.log", 5, data_dir),
            (
                (desktop_log or data_dir / "desktop.log").parent,
                "desktop.log",
                3,
                data_dir.parent if desktop_log is not None else data_dir,
            ),
        ):
            for suffix in ("", *(f".{number}" for number in range(1, backups + 1))):
                path = directory / f"{basename}{suffix}"
                content = _log_text(path, allowed_dir)
                if content is None:
                    continue
                encoded = content.encode("utf-8")
                if expanded_bytes + len(encoded) > MAX_BUNDLE_BYTES:
                    archive.writestr(
                        f"logs/{basename}.truncated.log",
                        "[older logs omitted by size limit]",
                    )
                    break
                expanded_bytes += len(encoded)
                archive.writestr(
                    f"logs/{basename.removesuffix('.log')}{suffix}.log", encoded
                )
    return output.getvalue()


def _settings_for_support(settings: AppSettings) -> dict[str, object]:
    """The settings without what the user wrote about themself or their work.

    A bundle is sent to other people. Custom instructions and presets are the
    user's own prose, like a transcript, so only their length is reported.
    """

    document: dict[str, Any] = settings.model_dump(mode="json")
    chat = document["chat"]
    chat["custom_instructions"] = f"[{len(chat['custom_instructions'])} characters]"
    for preset in chat["presets"]:
        preset["system_prompt"] = f"[{len(preset['system_prompt'] or '')} characters]"
    return document


async def export_diagnostics(
    data_dir: Path, service: SettingsService, store: SessionStore
) -> bytes:
    settings, providers, searches, runs = await asyncio.gather(
        asyncio.to_thread(service.get_settings),
        asyncio.to_thread(service.list_providers),
        asyncio.to_thread(service.list_search_profiles),
        store.list_runs(limit=25),
    )
    # Public profile conversion registers resolved credentials for exact-value
    # redaction of legacy logs before any file is read. No secrets are serialized.
    documents: dict[str, object] = {
        "versions.json": _versions(),
        "settings.json": _settings_for_support(settings),
        "health.json": {
            "providers": [profile.model_dump(mode="json") for profile in providers],
            "search_profiles": [
                profile.model_dump(mode="json") for profile in searches
            ],
            "memory_enabled": settings.memory.enabled,
            "note": "Stored health only; exporting does not contact providers.",
        },
        "runs.json": [
            {
                "id": run.id,
                "session_id": run.session_id,
                "status": run.status,
                "started_at": run.started_at,
                "completed_at": run.completed_at,
                "outcome": run.outcome,
                "error_code": run.error_code,
                "usage": run.usage,
            }
            for run in runs
        ],
    }
    return await asyncio.to_thread(
        _archive, data_dir, documents, config_module.config.desktop_log_path
    )
