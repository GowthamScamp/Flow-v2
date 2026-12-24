"""One code graph per workspace: built in the background, kept current by a watcher.

The index lives in ``<DATA_DIR>/graphs/<key>/`` — never in the user's
repository (B-019). Building and updating run on worker threads; the event
loop only coordinates. A file watcher (watchfiles, ~400 ms debounce) applies
edits incrementally, and listeners (open coding sessions) hear progress and
updates.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from watchfiles import Change, awatch

from ..tools.code.workspace_files import SKIP_DIRS
from .extract import language_of
from .index import BuildProgress, BuildStopped, CodeGraph, WorkspaceIndex
from .project import is_project_config

_log = logging.getLogger(__name__)
MAX_WORKSPACES = 6
#: How long after a failure before a build or a watcher is started again by
#: itself. The panel asks for the status every few seconds, and each time used to
#: start the same failing build over.
RETRY_AFTER_S = 30.0

Listener = Callable[[dict[str, Any]], Awaitable[None]]


def _key(root: Path) -> str:
    normalised = os.path.normcase(str(root.resolve()))
    return hashlib.sha256(normalised.encode()).hexdigest()[:16]


@dataclass
class _Entry:
    root: Path
    index: WorkspaceIndex
    state: str = "idle"  # idle | building | ready | error
    progress: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    build: asyncio.Task[None] | None = None
    watcher: asyncio.Task[None] | None = None
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    listeners: set[Listener] = field(default_factory=set)
    last_used: float = field(default_factory=time.monotonic)
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    #: When the last build, and the watcher, failed (``time.monotonic``).
    build_failed: float | None = None
    watch_failed: float | None = None
    #: The loop that owns this entry's tasks and events.
    loop: asyncio.AbstractEventLoop | None = None


def concerns_graph(
    root: Path, change: Change, path: str, has_folder: Callable[[str], bool]
) -> bool:
    """Whether a change on disk can change the graph.

    Judged below the workspace, not by the whole path: a project kept in a folder
    named ``build`` is a project all the same. A folder renamed, moved or deleted
    in one step is reported as itself, with nothing said about its files.
    """

    try:
        inside = Path(path).relative_to(root)
    except ValueError:
        return False
    if any(part in SKIP_DIRS for part in inside.parts):
        return False
    if language_of(path) is not None or is_project_config(inside.name):
        return True
    if change is Change.added:
        return os.path.isdir(path)
    return change is Change.deleted and has_folder(inside.as_posix())


def _running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


class CodeGraphRuntime:
    def __init__(
        self, data_dir: Path, *, watch_enabled: Callable[[], bool] = lambda: True
    ) -> None:
        self._data_dir = data_dir / "graphs"
        self._entries: dict[str, _Entry] = {}
        #: Read on each ensure, so turning the watcher off in Settings applies
        #: to the next session without a restart.
        self._watch_enabled = watch_enabled

    def _entry(self, root: Path) -> _Entry:
        key = _key(root)
        current = _running_loop()
        entry = self._entries.get(key)
        if entry is not None and current is not None and entry.loop is not current:
            # Tasks and events belong to the loop that made them. A new loop (a
            # restarted server, a test client) gets a fresh entry over the same
            # on-disk index, so the rebuild is a warm one.
            self._retire(entry)
            entry = _Entry(root=entry.root, index=entry.index, loop=current)
            self._entries[key] = entry
        if entry is None:
            if len(self._entries) >= MAX_WORKSPACES:
                oldest = min(self._entries, key=lambda k: self._entries[k].last_used)
                self._retire(self._entries.pop(oldest))
            entry = _Entry(
                root=root.resolve(),
                index=WorkspaceIndex(root, self._data_dir / key),
                loop=current,
            )
            self._entries[key] = entry
        entry.last_used = time.monotonic()
        return entry

    def _retire(self, entry: _Entry) -> None:
        """Stop an entry's tasks on whichever loop owns them."""

        owner = entry.loop
        if owner is None or owner is _running_loop():
            self._close(entry)
        elif not owner.is_closed():
            # Its index goes on to the entry replacing it, whose build may have
            # started by the time this runs: leave that one alone.
            owner.call_soon_threadsafe(self._close, entry, False)

    def _close(self, entry: _Entry, stop_build: bool = True) -> None:
        entry.stop.set()
        if stop_build:
            # Cancelling the task does not stop the thread it waits for, and closing
            # Flow would then wait for a large repository to be read to the end.
            entry.index.stop_build()
        for task in (entry.build, entry.watcher):
            if task is not None and not task.done():
                task.cancel()

    async def _emit(self, entry: _Entry, event: dict[str, Any]) -> None:
        for listener in list(entry.listeners):
            try:
                await listener(event)
            except Exception:
                # A closed session must not stop the others hearing the update.
                _log.debug("Code graph listener failed", exc_info=True)
                entry.listeners.discard(listener)

    async def ensure(self, root: str | Path) -> _Entry:
        """Start building (once) and watching this workspace; returns at once."""

        entry = self._entry(Path(root))
        if entry.build is None or (
            entry.state == "error"
            and entry.build.done()
            and _long_ago(entry.build_failed)
        ):
            self._start_build(entry)
        watching = entry.watcher is not None and not entry.watcher.done()
        if self._watch_enabled():
            if not watching and _long_ago(entry.watch_failed):
                if entry.state == "ready":
                    # Nothing was watching until now (updating by itself was off),
                    # so look once for what changed meanwhile.
                    self._start_build(entry)
                entry.stop = asyncio.Event()
                entry.watcher = asyncio.create_task(
                    self._watch(entry), name="codegraph-watch"
                )
        elif watching:
            entry.stop.set()
        return entry

    async def rebuild(self, root: str | Path) -> _Entry:
        entry = self._entry(Path(root))
        # By its state: a build that has ended may still be telling its listeners.
        if entry.state != "building":
            self._start_build(entry)
        return entry

    def _start_build(self, entry: _Entry) -> None:
        # Said now, not when the task first runs: the answer to "build it again"
        # was "ready", with the old numbers.
        entry.state = "building"
        entry.error = None
        entry.progress = {}
        entry.build = asyncio.create_task(self._build(entry), name="codegraph-build")

    async def _build(self, entry: _Entry) -> None:
        loop = asyncio.get_running_loop()
        last_sent = 0.0

        def progress(update: BuildProgress) -> None:
            nonlocal last_sent
            entry.progress = {
                "phase": update.phase,
                "done": update.done,
                "total": update.total,
            }
            now = time.monotonic()
            if now - last_sent > 0.5 or update.phase == "ready":
                last_sent = now
                asyncio.run_coroutine_threadsafe(
                    self._emit(entry, {"type": "graph_progress", **entry.progress}),
                    loop,
                )

        try:
            await asyncio.to_thread(entry.index.build, progress)
        except BuildStopped:
            return
        except Exception as exc:
            entry.state = "error"
            entry.error = str(exc)[:500] or type(exc).__name__
            entry.build_failed = time.monotonic()
            _log.warning("Code graph build failed for %s", entry.root, exc_info=True)
            await self._emit(
                entry, {"type": "graph_status", **await self._status(entry)}
            )
            return
        entry.state = "ready"
        entry.build_failed = None
        entry.ready.set()
        await self._emit(entry, {"type": "graph_status", **await self._status(entry)})

    async def _watch(self, entry: _Entry) -> None:
        def accept(change: Change, path: str) -> bool:
            return concerns_graph(entry.root, change, path, entry.index.has_folder)

        try:
            async for changes in awatch(
                entry.root,
                watch_filter=accept,
                debounce=400,
                step=100,
                stop_event=entry.stop,
                recursive=True,
            ):
                await entry.ready.wait()
                paths = [Path(path) for _change, path in changes]
                touched = await asyncio.to_thread(entry.index.update_files, paths)
                if touched:
                    await self._emit(
                        entry,
                        {
                            "type": "graph_updated",
                            "files": sorted(touched)[:200],
                            "version": entry.index.version,
                        },
                    )
        except asyncio.CancelledError:
            raise
        except Exception:
            # A watcher failure leaves the graph usable, just not live.
            entry.watch_failed = time.monotonic()
            _log.warning("Code graph watcher stopped for %s", entry.root, exc_info=True)

    async def touch(self, root: str | Path, paths: list[Path]) -> None:
        """Apply known edits now (the agent's own writes), ahead of the watcher."""

        entry = self._entries.get(_key(Path(root)))
        if entry is None or entry.state != "ready":
            return
        touched = await asyncio.to_thread(entry.index.update_files, paths)
        if touched:
            await self._emit(
                entry,
                {
                    "type": "graph_updated",
                    "files": sorted(touched),
                    "version": entry.index.version,
                },
            )

    def status_of(self, entry: _Entry) -> dict[str, Any]:
        return {
            "state": entry.state,
            "progress": entry.progress,
            "error": entry.error,
            **(entry.index.stats() if entry.state == "ready" else {}),
        }

    async def _status(self, entry: _Entry) -> dict[str, Any]:
        # On a thread: counting a large graph takes a while, and so does waiting
        # for an update that is being linked.
        return await asyncio.to_thread(self.status_of, entry)

    async def status(self, root: str | Path) -> dict[str, Any]:
        return await self._status(await self.ensure(root))

    async def graph(self, root: str | Path, *, wait: float = 0.0) -> CodeGraph | None:
        """A snapshot of the graph, or None while it is still being built, or
        when it could not be (``status`` says which)."""

        entry = await self.ensure(root)
        if entry.state == "building" and entry.build is not None and wait > 0:
            # For the build to end, not for it to succeed: one that fails, or has
            # failed, was waited for to the last second.
            await asyncio.wait({entry.build}, timeout=wait)
        if entry.state != "ready":
            return None
        return await asyncio.to_thread(entry.index.snapshot)

    def subscribe(self, root: str | Path, listener: Listener) -> Callable[[], None]:
        entry = self._entry(Path(root))
        entry.listeners.add(listener)
        return lambda: entry.listeners.discard(listener)

    async def shutdown(self) -> None:
        current = asyncio.get_running_loop()
        for entry in self._entries.values():
            self._retire(entry)
        tasks = [
            task
            for entry in self._entries.values()
            for task in (entry.build, entry.watcher)
            if task is not None and task.get_loop() is current
        ]
        await asyncio.gather(*tasks, return_exceptions=True)
        self._entries.clear()


def _long_ago(failed: float | None) -> bool:
    return failed is None or time.monotonic() - failed >= RETRY_AFTER_S


_runtime: CodeGraphRuntime | None = None


def get_codegraph_runtime() -> CodeGraphRuntime:
    global _runtime
    if _runtime is None:
        from .. import config as config_module
        from ..services import get_settings_service

        _runtime = CodeGraphRuntime(
            config_module.config.data_dir,
            watch_enabled=lambda: (
                get_settings_service().get_settings().code_graph.auto_update
            ),
        )
    return _runtime


def reset_codegraph() -> None:
    """Forget the runtime (tests, a changed data directory) without awaiting."""

    global _runtime
    if _runtime is not None:
        for entry in list(_runtime._entries.values()):
            _runtime._retire(entry)
        _runtime = None


async def shutdown_codegraph() -> None:
    global _runtime
    if _runtime is not None:
        await _runtime.shutdown()
        _runtime = None
