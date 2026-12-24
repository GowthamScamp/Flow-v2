"""Bounded, redacted app-data tool output. Provider IDs never become paths."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time
import uuid
from collections.abc import Collection
from pathlib import Path

from pydantic import BaseModel

from ..audit import redact_sensitive

MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_RUN_BYTES = 20 * 1024 * 1024
MAX_STORE_BYTES = 256 * 1024 * 1024
#: Output written this recently is never taken for a deleted task's: its run may
#: have begun after the caller read which runs there are.
JUST_WRITTEN_SECONDS = 600.0
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_STORE_LOCK = threading.RLock()
#: How much each store holds, as last counted and added to since. Counting means
#: looking at every file kept, which after some months is tens of thousands of
#: them, and it used to be done for every output saved.
_KEPT_BYTES: dict[str, int] = {}


class ToolOutputResponse(BaseModel):
    content: str
    truncated: bool
    byte_size: int


class ToolOutputStore:
    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "tool-output"

    def _path(self, run_id: str, call_id: str) -> Path:
        if not _RUN_ID.fullmatch(run_id) or not call_id or len(call_id) > 256:
            raise ValueError("invalid tool output identity")
        if _is_link(self.root):
            raise OSError("tool output directory must not be a link")
        directory = self.root / run_id
        if _is_link(directory):
            raise OSError("tool output run directory must not be a link")
        digest = hashlib.sha256(call_id.encode("utf-8")).hexdigest()
        path = directory / digest
        if _is_link(path):
            raise OSError("tool output file must not be a link")
        return path

    def save(
        self, run_id: str, call_id: str, text: str, truncated: bool = False
    ) -> bool:
        with _STORE_LOCK:
            return self._save(run_id, call_id, text, truncated)

    def _save(self, run_id: str, call_id: str, text: str, truncated: bool) -> bool:
        path = self._path(run_id, call_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        safe = str(redact_sensitive(text, limit=MAX_OUTPUT_BYTES))
        payload = safe.encode("utf-8")
        truncated = truncated or len(payload) > MAX_OUTPUT_BYTES
        payload = (
            payload[:MAX_OUTPUT_BYTES].decode("utf-8", errors="ignore").encode("utf-8")
        )
        if truncated:
            payload += b"\n[retained output truncated at 2 MiB]\n"
        used = sum(
            item.stat().st_size
            for item in path.parent.iterdir()
            if item.is_file() and not item.is_symlink() and item != path
        )
        if used + len(payload) > MAX_RUN_BYTES:
            return False
        kept = _KEPT_BYTES.get(str(self.root))
        if kept is None or kept + len(payload) > MAX_STORE_BYTES:
            self.prune(0, reserve=len(payload))
            kept = _KEPT_BYTES.get(str(self.root), 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("xb") as handle:
                os.chmod(temporary, 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
            _KEPT_BYTES[str(self.root)] = kept + len(payload)
        finally:
            temporary.unlink(missing_ok=True)
        return True

    def read(self, run_id: str, call_id: str) -> ToolOutputResponse:
        with _STORE_LOCK:
            return self._read(run_id, call_id)

    def _read(self, run_id: str, call_id: str) -> ToolOutputResponse:
        path = self._path(run_id, call_id)
        with path.open("rb") as handle:
            payload = handle.read(MAX_OUTPUT_BYTES + 128)
        text = payload.decode("utf-8", errors="replace")
        return ToolOutputResponse(
            content=str(redact_sensitive(text, limit=MAX_OUTPUT_BYTES + 128)),
            truncated="[retained output truncated" in text,
            byte_size=len(payload),
        )

    def prune(self, cutoff: float, *, reserve: int = 0) -> None:
        with _STORE_LOCK:
            self._prune(cutoff, reserve=reserve)

    def _prune(self, cutoff: float, *, reserve: int = 0) -> None:
        if not self.root.exists() or _is_link(self.root):
            _KEPT_BYTES.pop(str(self.root), None)
            return
        files: list[tuple[float, int, Path]] = []
        for directory in self.root.iterdir():
            if _is_link(directory) or not directory.is_dir():
                continue
            for path in directory.iterdir():
                if _is_link(path) or not path.is_file():
                    continue
                stat = path.stat()
                if stat.st_mtime < cutoff or (
                    path.name.endswith(".tmp") and stat.st_mtime < time.time() - 3600
                ):
                    path.unlink(missing_ok=True)
                else:
                    files.append((stat.st_mtime, stat.st_size, path))
            if not any(directory.iterdir()):
                directory.rmdir()
        total = sum(size for _, size, _ in files) + reserve
        for _, size, path in sorted(files):
            if total <= MAX_STORE_BYTES:
                break
            path.unlink(missing_ok=True)
            total -= size
        _KEPT_BYTES[str(self.root)] = total - reserve

    def forget_runs(self, keep: Collection[str]) -> int:
        """Delete the output of every run not in ``keep``, the runs that still
        exist; how many runs' output went.

        A deleted task's rows go at once, and its output used to stay until its own
        time or size limit. Output written in the last few minutes is left for the
        next call (``JUST_WRITTEN_SECONDS``), and links are never followed.
        """

        with _STORE_LOCK:
            return self._forget_runs(keep)

    def _forget_runs(self, keep: Collection[str]) -> int:
        if not self.root.exists() or _is_link(self.root):
            return 0
        kept = frozenset(keep)
        recent = time.time() - JUST_WRITTEN_SECONDS
        runs = freed = 0
        for directory in self.root.iterdir():
            if directory.name in kept or _is_link(directory) or not directory.is_dir():
                continue
            files = [
                (path, path.stat())
                for path in directory.iterdir()
                if not _is_link(path) and path.is_file()
            ]
            if any(stat.st_mtime >= recent for _, stat in files):
                continue
            try:
                for path, stat in files:
                    path.unlink(missing_ok=True)
                    freed += stat.st_size
                directory.rmdir()
            except OSError:
                # Open in another program, or holding something Flow did not put
                # there. The rest still goes, and this is tried again next time.
                logging.getLogger(__name__).info(
                    "Could not remove all of a deleted run's output", exc_info=True
                )
                continue
            runs += 1
        known = _KEPT_BYTES.get(str(self.root))
        if known is not None:
            _KEPT_BYTES[str(self.root)] = max(0, known - freed)
        return runs


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())
