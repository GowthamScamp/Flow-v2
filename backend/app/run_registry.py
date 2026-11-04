"""Process-local coordination for session runs and workspace mutations.

Flow is a single-user local server, so an event-loop-owned registry is
enough to prevent a REST revert racing an agent run in the same workspace.
External editors remain protected by the file helpers' optimistic hash checks.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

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

    task.add_done_callback(release)


def cancel_session_run(session_id: str) -> bool:
    entry = _SESSION_RUNS.get(session_id)
    if entry is None or entry.task.done():
        _SESSION_RUNS.pop(session_id, None)
        return False
    if entry.cancel is not None:
        entry.cancel()
    else:
        entry.task.cancel()
    return True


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
    "WorkspaceBusyError",
    "active_session_run_id",
    "active_session_task",
    "begin_workspace_mutation",
    "cancel_session_run",
    "canonical_workspace_key",
    "end_workspace_mutation",
    "register_session_run",
    "reserve_workspace",
    "resolve_session_approval",
    "session_run_active",
    "shutdown_session_runs",
    "workspace_mutation_active",
    "workspace_run_active",
]
