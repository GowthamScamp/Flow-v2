"""Append-only, secret-aware JSONL audit trail."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import threading
import time
from collections.abc import Generator, Iterable, Iterator
from itertools import islice
from pathlib import Path
from typing import Any

from .file_security import ensure_private_directory, ensure_private_file
from .text_safety import well_formed

_REDACTED = "[REDACTED]"
_KNOWN_SECRETS: set[str] = set()
_SECRET_SNAPSHOT: tuple[str, ...] = ()
_SECRET_LOCK = threading.RLock()
_TOKEN_PATTERNS = [
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
    re.compile(r"(?i)\b(?:sk|tvly|ghp|github_pat|xox[baprs])[-_][A-Za-z0-9_-]{8,}"),
    re.compile(
        r"(?i)(\b(?:api[_-]?key|token|access[_-]?token|refresh[_-]?token|password|passwd|client[_-]?secret)\b['\"]?\s*[:=]\s*)"
        r"(?:['\"]?)[^\s,'\"}]+"
    ),
    re.compile(r"(?i)(https?://)[^/@:\s]+:[^/@\s]+@"),
    re.compile(
        r"(?im)(\b(?:authorization|proxy-authorization|cookie|set-cookie)['\"]?\s*[:=]\s*)"
        r"[^\r\n]+"
    ),
]


def register_secret(value: str | None) -> None:
    """Remember credential values only in memory, including retired credentials.

    Short values are handled by key/header patterns to avoid replacing ordinary
    words throughout logs. Never persist or expose this registry in diagnostics.
    """
    global _SECRET_SNAPSHOT
    if value and len(value) >= 8:
        with _SECRET_LOCK:
            if value not in _KNOWN_SECRETS:
                _KNOWN_SECRETS.add(value)
                _SECRET_SNAPSHOT = tuple(sorted(_KNOWN_SECRETS, key=len, reverse=True))


def secret_forms(values: Iterable[str]) -> tuple[str, ...]:
    """How a program may print these values, for ``hide_forms``: as they are, a line
    at a time, or as a quoted string.

    Longest first, so one that starts like another does not leave the rest of it.
    Under four characters nothing is hidden: it would take ordinary words apart.
    """

    forms: set[str] = set()
    for value in values:
        for part in {value, *value.splitlines()}:
            forms |= {part, json.dumps(part)[1:-1], repr(part)[1:-1]}
    long_enough = {form for form in forms if len(form.strip()) >= 4}
    return tuple(sorted(long_enough, key=len, reverse=True))


def hide_forms(text: str, forms: Iterable[str]) -> str:
    for form in forms:
        text = text.replace(form, "[secret]")
    return text


def _sensitive_key(key: object) -> bool:
    value = str(key).strip().lower().replace("-", "_")
    if value.endswith(("_ref", "_reference", "_id", "_name")):
        return False
    compact = value.replace("_", "")
    return compact in {
        "apikey",
        "token",
        "accesstoken",
        "refreshtoken",
        "idtoken",
        "password",
        "passwd",
        "secret",
        "clientsecret",
        "credential",
        "authorization",
        "proxyauthorization",
        "cookie",
        "setcookie",
        "privatekey",
    } or compact.endswith(
        ("apikey", "accesstoken", "refreshtoken", "clientsecret", "privatekey")
    )


def _redact_string(value: str) -> str:
    output = value
    with _SECRET_LOCK:
        secrets = _SECRET_SNAPSHOT
    for secret in secrets:
        output = output.replace(secret, _REDACTED)
    for index, pattern in enumerate(_TOKEN_PATTERNS):
        if index == 0:
            output = pattern.sub(f"Bearer {_REDACTED}", output)
        elif index == 2:
            output = pattern.sub(lambda match: match.group(1) + _REDACTED, output)
        elif index == 3:
            output = pattern.sub(lambda match: match.group(1) + _REDACTED + "@", output)
        elif index == 4:
            output = pattern.sub(lambda match: match.group(1) + _REDACTED, output)
        else:
            output = pattern.sub(_REDACTED, output)
    return output


def redact_sensitive(
    value: Any, *, limit: int = 2000, key: object | None = None
) -> Any:
    """Recursively remove secrets and bound audit payload size.

    Key-aware redaction catches structured credentials while string scanning
    catches tokens embedded in commands, provider errors and HTTP headers.
    """
    if key is not None and _sensitive_key(key):
        return _REDACTED
    if isinstance(value, str):
        value = _redact_string(value)
        if len(value) > limit:
            return value[:limit] + f"… (+{len(value) - limit} chars)"
        return value
    if isinstance(value, dict):
        return {
            str(child_key): redact_sensitive(child_value, limit=limit, key=child_key)
            for child_key, child_value in list(value.items())[:100]
        }
    if isinstance(value, (list, tuple, set, frozenset)):
        items = list(value)
        output = [redact_sensitive(item, limit=limit) for item in items[:50]]
        if len(items) > 50:
            output.append(f"… (+{len(items) - 50} items)")
        return output
    return value


def _timestamp(record: dict[str, Any]) -> float:
    try:
        return float(record.get("ts", 0))
    except (TypeError, ValueError):
        return 0.0


class AuditLog:
    def __init__(
        self, path: str | Path, *, max_bytes: int = 20 * 1024 * 1024, backups: int = 5
    ) -> None:
        self._path = Path(path)
        ensure_private_directory(self._path.parent)
        ensure_private_file(self._path)
        self._lock = asyncio.Lock()
        #: Held by the thread that writes: it outlives the call that started it.
        self._writing = threading.Lock()
        self.dropped = 0
        self._max_bytes = max(1_024, max_bytes)
        self._backups = max(1, backups)

    @property
    def path(self) -> Path:
        return self._path

    def _append(self, record: dict[str, Any]) -> None:
        with self._writing:
            self._write_sync(record)

    def _write_sync(self, record: dict[str, Any]) -> None:
        try:
            size = self._path.stat().st_size
        except FileNotFoundError:
            size = 0
        if size >= self._max_bytes:
            self._rotate_sync()
        # Keep ownership local to one write. A cached append handle leaked when
        # callers created a short-lived AuditLog, and it also held the file open
        # across retention/rotation boundaries on Windows.
        with self._path.open("a", encoding="utf-8") as handle:
            ensure_private_file(self._path)
            handle.write(well_formed(json.dumps(record, ensure_ascii=False)) + "\n")
            handle.flush()

    def _rotate_sync(self) -> None:
        oldest = self._path.with_name(f"{self._path.name}.{self._backups}")
        if oldest.exists():
            oldest.unlink()
        for index in range(self._backups - 1, 0, -1):
            source = self._path.with_name(f"{self._path.name}.{index}")
            if source.exists():
                source.replace(self._path.with_name(f"{self._path.name}.{index + 1}"))
        if self._path.exists():
            self._path.replace(self._path.with_name(f"{self._path.name}.1"))

    def close(self) -> None:
        # Kept for API compatibility with process-level reset/shutdown paths.
        # Writes own and close their handles synchronously.
        return None

    async def record(
        self, event: str, session_id: str | None = None, **fields: Any
    ) -> None:
        safe_fields = redact_sensitive(fields)
        record = {
            "ts": time.time(),
            "event": event,
            "session_id": session_id,
            **safe_fields,
        }
        try:
            async with self._lock:
                await asyncio.to_thread(self._append, record)
        except Exception:
            self.dropped += 1
            self.close()

    async def tool_call(
        self,
        session_id: str | None,
        name: str,
        args: dict[str, Any],
        *,
        tool_call_id: str | None = None,
        run_id: str | None = None,
        turn_id: str | None = None,
    ) -> None:
        await self.record(
            "tool_call",
            session_id,
            tool=name,
            args=args,
            tool_call_id=tool_call_id,
            run_id=run_id,
            turn_id=turn_id,
        )

    async def tool_result(
        self,
        session_id: str | None,
        name: str,
        ok: bool,
        summary: str,
        *,
        tool_call_id: str | None = None,
        duration_ms: float | None = None,
        outcome: str | None = None,
    ) -> None:
        await self.record(
            "tool_result",
            session_id,
            tool=name,
            ok=ok,
            summary=summary,
            tool_call_id=tool_call_id,
            duration_ms=duration_ms,
            outcome=outcome,
        )

    async def approval(
        self,
        session_id: str | None,
        kind: str,
        summary: str,
        approved: bool,
        edited: bool,
        *,
        actor: str = "local_user",
        decision: str | None = None,
        duration_ms: int | None = None,
        remember_session: bool = False,
        tool_call_id: str | None = None,
        run_id: str | None = None,
        turn_id: str | None = None,
    ) -> None:
        await self.record(
            "approval",
            session_id,
            kind=kind,
            summary=summary,
            approved=approved,
            edited=edited,
            actor=actor,
            decision=decision,
            duration_ms=duration_ms,
            remember_session=remember_session,
            tool_call_id=tool_call_id,
            run_id=run_id,
            turn_id=turn_id,
        )

    async def turn(self, session_id: str | None, phase: str, **fields: Any) -> None:
        await self.record(f"turn_{phase}", session_id, **fields)

    def _paths_oldest_first(self) -> list[Path]:
        paths = [
            self._path.with_name(f"{self._path.name}.{index}")
            for index in range(self._backups, 0, -1)
        ]
        paths.append(self._path)
        return [path for path in paths if path.exists()]

    def _iter_records(self) -> Iterator[dict[str, Any]]:
        """Iterate retained records chronologically across rotations.

        Re-redacted on every read/export. Audit files are local files and may have
        been created by an older version or tampered with outside the process.
        """
        with contextlib.closing(self._stored_records()) as records:
            for record in records:
                yield redact_sensitive(record)

    def _stored_records(self) -> Generator[dict[str, Any]]:
        """The records as they are on disk: only to look at, never to hand out."""
        for path in self._paths_oldest_first():
            try:
                # A power cut can leave half a character. Read strictly, that one
                # line ended every clean-up and export of the whole log.
                with path.open("r", encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        try:
                            record = json.loads(line)
                        except (json.JSONDecodeError, UnicodeError):
                            continue
                        if isinstance(record, dict):
                            yield record
            except OSError:
                # Rotation can move a file between path discovery and open.
                continue

    def _paths_newest_first(self) -> list[Path]:
        paths = [self._path]
        paths.extend(
            self._path.with_name(f"{self._path.name}.{index}")
            for index in range(1, self._backups + 1)
        )
        return [path for path in paths if path.exists()]

    @staticmethod
    def _reverse_lines(path: Path, *, block_size: int = 64 * 1024) -> Iterator[bytes]:
        """Read a JSONL file backwards with bounded memory."""

        with path.open("rb") as handle:
            handle.seek(0, 2)
            position = handle.tell()
            remainder = b""
            while position > 0:
                size = min(block_size, position)
                position -= size
                handle.seek(position)
                parts = (handle.read(size) + remainder).split(b"\n")
                remainder = parts[0]
                for line in reversed(parts[1:]):
                    if line:
                        yield line
            if remainder:
                yield remainder

    def _iter_records_newest(self) -> Iterator[dict[str, Any]]:
        """Iterate newest-first and stop reading once the requested page is full."""

        for path in self._paths_newest_first():
            try:
                for raw in self._reverse_lines(path):
                    try:
                        record = json.loads(raw.decode("utf-8"))
                    except (json.JSONDecodeError, UnicodeError):
                        continue
                    if isinstance(record, dict):
                        yield redact_sensitive(record)
            except OSError:
                continue

    def tail(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return bounded recent retained records, oldest-first."""
        if limit <= 0:
            return []
        newest = list(islice(self._iter_records_newest(), min(limit, 10_000)))
        newest.reverse()
        return newest

    def query(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        event: str | None = None,
        session_id: str | None = None,
        run_id: str | None = None,
        outcome: str | None = None,
    ) -> list[dict[str, Any]]:
        """Filtered newest-first pagination with bounded result memory."""
        if limit <= 0 or offset < 0:
            return []
        page: list[dict[str, Any]] = []
        skipped = 0
        for entry in self._iter_records_newest():
            if (
                (event is None or entry.get("event") == event)
                and (session_id is None or entry.get("session_id") == session_id)
                and (run_id is None or entry.get("run_id") == run_id)
                and (outcome is None or entry.get("outcome") == outcome)
            ):
                if skipped < offset:
                    skipped += 1
                    continue
                page.append(entry)
                if len(page) >= min(limit, 10_000):
                    break
        return page

    def iter_jsonl(
        self,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
    ) -> Iterator[str]:
        """Stream redacted retained records without loading the log into memory."""
        for record in self._iter_records():
            if session_id is not None and record.get("session_id") != session_id:
                continue
            if run_id is not None and record.get("run_id") != run_id:
                continue
            yield json.dumps(record, ensure_ascii=False) + "\n"

    def _prune_older_than_sync(
        self, cutoff: float, stop: threading.Event
    ) -> dict[str, int]:
        """Atomically retain only records at or after a Unix timestamp.

        Everything kept is rewritten into one file and the rotated ones are
        removed, so a file that cannot be read now would lose its records.
        Then nothing is changed, and the next pass tries again. Nor is it when
        no record is old enough. ``kept`` counts what was written again.
        """

        self.close()
        for path in self._paths_oldest_first():
            try:
                with path.open("rb") as handle:
                    handle.read(1)
            except OSError:
                logging.getLogger(__name__).warning(
                    "Audit retention waits: %s cannot be read", path.name
                )
                return {"kept": 0, "removed": 0}
        with contextlib.closing(self._stored_records()) as records:
            if not any(_timestamp(record) < cutoff for record in records):
                # No reason to write the whole log out again at every launch.
                return {"kept": 0, "removed": 0}
        temp = self._path.with_name(f".{self._path.name}.retention.tmp")
        kept = 0
        removed = 0
        try:
            with temp.open("w", encoding="utf-8") as handle:
                for record in self._iter_records():
                    if stop.is_set():
                        return {"kept": 0, "removed": 0}
                    if _timestamp(record) < cutoff:
                        removed += 1
                        continue
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                    kept += 1
                handle.flush()
            temp.replace(self._path)
            for index in range(1, self._backups + 1):
                try:
                    self._path.with_name(f"{self._path.name}.{index}").unlink(
                        missing_ok=True
                    )
                except OSError:
                    continue
        finally:
            with contextlib.suppress(OSError):
                temp.unlink(missing_ok=True)
        return {"kept": kept, "removed": removed}

    async def prune_older_than(self, cutoff: float) -> dict[str, int]:
        stop = threading.Event()

        def prune() -> dict[str, int]:
            with self._writing:
                return self._prune_older_than_sync(float(cutoff), stop)

        async with self._lock:
            try:
                return await asyncio.to_thread(prune)
            except asyncio.CancelledError:
                # Flow is closing. The thread goes on alone, so it is told to leave
                # the log as it is, and what is recorded now waits for that.
                stop.set()
                raise


_audit: AuditLog | None = None


def get_audit_log() -> AuditLog:
    global _audit
    if _audit is None:
        from .config import config

        _audit = AuditLog(config.audit_path)
    return _audit


def reset_audit_log() -> None:
    global _audit
    if _audit is not None:
        _audit.close()
    _audit = None
