"""Process-local coordination for session runs and workspace mutations.

Flow is a single-user local server, so an event-loop-owned registry is
enough to prevent a REST revert racing an agent run in the same workspace.
External editors remain protected by the file helpers' optimistic hash checks.

The registry also keeps a small activity model -- is anything running, how
many runs, and which desktop app computer use is driving -- that the desktop
shell watches to arm the global stop key and show the "Flow is using ..."
indicator.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

#: (id, approved, edited content, for this session, always allow, note to the agent)
ApprovalAnswer = Callable[[str, bool, str | None, bool, bool, str | None], None]

#: How long something the user just asked for outlasts a short reservation.
SHORT_RESERVATION_WAIT_S = 10.0


@dataclass
class ActiveRun:
    task: asyncio.Task[None]
    workspace_key: str | None
    cancel: Callable[[], None] | None = None
    approval: ApprovalAnswer | None = None
    run_id: str | None = None


class WorkspaceBusyError(RuntimeError):
    """Another conversation's run is working in this folder."""


_SESSION_RUNS: dict[str, ActiveRun] = {}
_MUTATING_WORKSPACES: set[str] = set()

#: Longest app name the activity model carries; the indicator shows one line.
USING_APP_MAX_CHARS = 120


@dataclass(frozen=True)
class ActivitySnapshot:
    """What Flow is doing right now, as the desktop shell needs to know it."""

    busy: bool
    runs: int
    using_app: str | None

    def as_dict(self) -> dict[str, object]:
        return {"busy": self.busy, "runs": self.runs, "using_app": self.using_app}


class ActivitySubscription:
    """One reader's view of the activity model, coalesced to the newest state.

    Publishing only replaces the held snapshot and sets an event, so a reader
    that falls behind sees the newest state the next time it looks and skips
    the ones in between. Nothing queues up behind a slow reader and no
    publisher ever waits for one.

    A subscription belongs to the event loop it was created on. Publishers on
    another thread hand the update to that loop instead of touching it.
    """

    def __init__(
        self, initial: ActivitySnapshot, loop: asyncio.AbstractEventLoop
    ) -> None:
        self._latest = initial
        self._unread = True
        self._closed = False
        self._loop = loop
        self._event = asyncio.Event()

    @property
    def latest(self) -> ActivitySnapshot:
        return self._latest

    @property
    def closed(self) -> bool:
        return self._closed

    def take(self) -> ActivitySnapshot | None:
        """Return the snapshot not yet read, or ``None`` when there is none."""

        if not self._unread:
            return None
        self._unread = False
        return self._latest

    async def wait(self, timeout_s: float | None = None) -> bool:
        """Wait for an unread snapshot or for ``close``; ``False`` on timeout."""

        if self._unread or self._closed:
            return True
        self._event.clear()
        try:
            async with asyncio.timeout(timeout_s):
                await self._event.wait()
        except TimeoutError:
            return False
        return True

    async def next(self, timeout_s: float | None = None) -> ActivitySnapshot | None:
        """The next unread snapshot, or ``None`` on timeout or once closed."""

        await self.wait(timeout_s)
        return self.take()

    def close(self) -> None:
        """End the subscription and wake its reader."""

        self._call(self._apply_close)

    def offer(self, snapshot: ActivitySnapshot) -> None:
        """Make ``snapshot`` the newest state, waking the reader if it changed."""

        self._call(self._apply, snapshot)

    def _call(self, apply: Callable[..., None], *args: object) -> None:
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            apply(*args)
        elif not self._loop.is_closed():
            self._loop.call_soon_threadsafe(apply, *args)

    def _apply(self, snapshot: ActivitySnapshot) -> None:
        if self._closed or snapshot == self._latest:
            return
        self._latest = snapshot
        self._unread = True
        self._event.set()

    def _apply_close(self) -> None:
        self._closed = True
        self._event.set()


# The activity model may be touched from a computer-use worker thread, so its
# few pieces of shared state sit behind one lock. Offers never block.
_ACTIVITY_LOCK = threading.Lock()
_ACTIVITY_SUBSCRIBERS: set[ActivitySubscription] = set()
_USING_APP: str | None = None


def _current_activity() -> ActivitySnapshot:
    runs = sum(1 for entry in list(_SESSION_RUNS.values()) if not entry.task.done())
    using_app = _USING_APP
    return ActivitySnapshot(
        busy=runs > 0 or using_app is not None, runs=runs, using_app=using_app
    )


def _publish_activity() -> None:
    """Offer the current state to every reader; each drops it if unchanged."""

    with _ACTIVITY_LOCK:
        snapshot = _current_activity()
        for subscription in list(_ACTIVITY_SUBSCRIBERS):
            try:
                subscription.offer(snapshot)
            except Exception:
                # A reader whose loop is going away must not stop a run from
                # registering or finishing.
                logger.warning("activity reader could not be updated", exc_info=True)


def activity_snapshot() -> ActivitySnapshot:
    with _ACTIVITY_LOCK:
        return _current_activity()


def subscribe_activity() -> ActivitySubscription:
    """Start reading activity; the first ``take`` returns the current state.

    Call from a coroutine on the loop that will read it, and always pair with
    ``unsubscribe_activity``.
    """

    loop = asyncio.get_running_loop()
    with _ACTIVITY_LOCK:
        subscription = ActivitySubscription(_current_activity(), loop)
        _ACTIVITY_SUBSCRIBERS.add(subscription)
    return subscription


def unsubscribe_activity(subscription: ActivitySubscription) -> None:
    with _ACTIVITY_LOCK:
        _ACTIVITY_SUBSCRIBERS.discard(subscription)
    subscription.close()


def activity_subscriber_count() -> int:
    with _ACTIVITY_LOCK:
        return len(_ACTIVITY_SUBSCRIBERS)


def close_activity_subscriptions() -> None:
    """End every reader, so open activity streams let the server shut down."""

    with _ACTIVITY_LOCK:
        subscriptions = list(_ACTIVITY_SUBSCRIBERS)
    for subscription in subscriptions:
        subscription.close()


def set_using_app(name: str | None) -> None:
    """Record which desktop app computer use is driving, or ``None`` for none.

    The desktop shell shows its always-on-top indicator exactly while this is
    set, so computer-use code sets it before its first action and clears it
    when it lets go of the desktop.
    """

    global _USING_APP
    cleaned = " ".join(name.split())[:USING_APP_MAX_CHARS] if name else ""
    with _ACTIVITY_LOCK:
        _USING_APP = cleaned or None
    _publish_activity()


def canonical_workspace_key(root: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.realpath(Path(root)))


def active_session_task(session_id: str | None) -> asyncio.Task[None] | None:
    if not session_id:
        return None
    entry = _SESSION_RUNS.get(session_id)
    if entry is None:
        return None
    task = entry.task
    if task.done():
        _SESSION_RUNS.pop(session_id, None)
        return None
    return task


def active_session_run_id(session_id: str | None) -> str | None:
    """Return the durable identity reserved for a live session run."""

    if not session_id:
        return None
    entry = _SESSION_RUNS.get(session_id)
    if entry is None:
        return None
    if entry.task.done():
        _SESSION_RUNS.pop(session_id, None)
        return None
    return entry.run_id


def session_run_active(session_id: str | None) -> bool:
    return active_session_task(session_id) is not None


def workspace_run_active(root: str | os.PathLike[str]) -> bool:
    key = canonical_workspace_key(root)
    stale: list[str] = []
    active = False
    for session_id, entry in _SESSION_RUNS.items():
        task = entry.task
        workspace_key = entry.workspace_key
        if task.done():
            stale.append(session_id)
        elif workspace_key == key:
            active = True
    for session_id in stale:
        _SESSION_RUNS.pop(session_id, None)
    return active


def workspace_mutation_active(root: str | os.PathLike[str]) -> bool:
    return canonical_workspace_key(root) in _MUTATING_WORKSPACES


def register_session_run(
    session_id: str,
    task: asyncio.Task[None],
    *,
    workspace_root: str | os.PathLike[str] | None = None,
    cancel: Callable[[], None] | None = None,
    approval: ApprovalAnswer | None = None,
    run_id: str | None = None,
) -> None:
    if session_run_active(session_id):
        raise RuntimeError("session already has an active run")
    workspace_key = (
        canonical_workspace_key(workspace_root) if workspace_root is not None else None
    )
    if workspace_key is not None and workspace_key in _MUTATING_WORKSPACES:
        raise RuntimeError("workspace has an active file mutation")
    # Two agents in one folder overwrite each other's edits and test each other's
    # half-finished work.
    if workspace_root is not None and workspace_run_active(workspace_root):
        raise WorkspaceBusyError(
            "Another conversation is working in this folder. Wait for it to finish, or "
            "stop it, then send this again."
        )
    _SESSION_RUNS[session_id] = ActiveRun(task, workspace_key, cancel, approval, run_id)

    def release(done: asyncio.Task[None], sid: str = session_id) -> None:
        entry = _SESSION_RUNS.get(sid)
        if entry is not None and entry.task is done:
            _SESSION_RUNS.pop(sid, None)
        _publish_activity()

    task.add_done_callback(release)
    _publish_activity()


def cancel_session_run(session_id: str) -> bool:
    entry = _SESSION_RUNS.get(session_id)
    if entry is None or entry.task.done():
        _SESSION_RUNS.pop(session_id, None)
        _publish_activity()
        return False
    if entry.cancel is not None:
        entry.cancel()
    else:
        entry.task.cancel()
    return True


def cancel_all_session_runs() -> int:
    """Ask every active run to stop, as ``cancel_session_run`` does, and return.

    This is the stop key's path, so it neither waits for runs to unwind nor
    reaps them: each run's own completion releases its registry entry. A run
    whose cooperative stop raises is cancelled outright instead, so one broken
    callback cannot leave the rest running.
    """

    cancelled = 0
    for session_id, entry in list(_SESSION_RUNS.items()):
        if entry.task.done():
            _SESSION_RUNS.pop(session_id, None)
            continue
        try:
            if entry.cancel is not None:
                entry.cancel()
            else:
                entry.task.cancel()
        except Exception:
            logger.warning(
                "cooperative stop failed; cancelling the run outright", exc_info=True
            )
            entry.task.cancel()
        cancelled += 1
    _publish_activity()
    return cancelled


def resolve_session_approval(
    session_id: str,
    approval_id: str,
    approved: bool,
    edited: str | None = None,
    remember_session: bool = False,
    always_allow: bool = False,
    note: str | None = None,
) -> bool:
    """Deliver an approval to the active run, including after renderer reconnect."""

    entry = _SESSION_RUNS.get(session_id)
    if entry is None or entry.task.done() or entry.approval is None:
        if entry is not None and entry.task.done():
            _SESSION_RUNS.pop(session_id, None)
        return False
    entry.approval(approval_id, approved, edited, remember_session, always_allow, note)
    return True


async def shutdown_session_runs(grace_seconds: float = 15.0) -> None:
    """Cooperatively stop and then reap every active agent task.

    Runs get ``grace_seconds`` to finish on their own after being asked to
    stop; whatever is still running after that is cancelled outright.
    """

    entries = [entry for entry in _SESSION_RUNS.values() if not entry.task.done()]
    for entry in entries:
        if entry.cancel is not None:
            entry.cancel()
        else:
            entry.task.cancel()
    tasks = [entry.task for entry in entries]
    if tasks:
        _done, pending = await asyncio.wait(tasks, timeout=max(0.1, grace_seconds))
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
    _SESSION_RUNS.clear()
    _publish_activity()


def begin_workspace_mutation(root: str | os.PathLike[str]) -> str | None:
    """Reserve a workspace, or return ``None`` if an agent/mutation owns it."""

    key = canonical_workspace_key(root)
    if key in _MUTATING_WORKSPACES or workspace_run_active(root):
        return None
    _MUTATING_WORKSPACES.add(key)
    return key


async def reserve_workspace(
    root: str | os.PathLike[str], *, wait_s: float = 0.0
) -> str | None:
    """Reserve a workspace, outlasting another short reservation for ``wait_s``.

    Two previews at one moment, or a rewind right after one, are not "another run".
    A run owning the workspace still refuses at once.
    """

    key = begin_workspace_mutation(root)
    deadline = time.monotonic() + wait_s
    while (
        key is None and workspace_mutation_active(root) and time.monotonic() < deadline
    ):
        await asyncio.sleep(0.05)
        key = begin_workspace_mutation(root)
    return key


def end_workspace_mutation(key: str) -> None:
    _MUTATING_WORKSPACES.discard(key)


__all__ = [
    "USING_APP_MAX_CHARS",
    "ActivitySnapshot",
    "ActivitySubscription",
    "WorkspaceBusyError",
    "active_session_run_id",
    "active_session_task",
    "activity_snapshot",
    "activity_subscriber_count",
    "begin_workspace_mutation",
    "cancel_all_session_runs",
    "cancel_session_run",
    "canonical_workspace_key",
    "close_activity_subscriptions",
    "end_workspace_mutation",
    "register_session_run",
    "reserve_workspace",
    "resolve_session_approval",
    "session_run_active",
    "set_using_app",
    "shutdown_session_runs",
    "subscribe_activity",
    "unsubscribe_activity",
    "workspace_mutation_active",
    "workspace_run_active",
]
