"""Going back to one of a conversation's prompts: its files, its messages, or both.

Nothing is deleted. The messages stay as another version of the conversation, once
the next prompt is sent, and restoring files takes a snapshot of what it replaces.
"""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from .checkpoints import CheckpointError, RollbackResult, TurnCheckpoints
from .memory.db import ArtifactRow, SessionStore
from .memory.tree import BranchError
from .run_registry import end_workspace_mutation, reserve_workspace


class NothingToUndoError(RuntimeError):
    """The turn is not rolled back."""


async def checkpoint_to_restore(
    store: SessionStore, session_id: str, seq: int
) -> ArtifactRow | None:
    """The snapshot from just before prompt ``seq``, or None if nothing changed since.

    A turn only takes a snapshot when something may change, so this is the first one
    at or after that prompt on the branch being shown. Refuses anything but a prompt
    on that branch.
    """

    path = await store.path(session_id)
    index = next((i for i, entry in enumerate(path) if entry.seq == seq), None)
    if index is None:
        raise BranchError("That message is not in the version being shown.")
    if path[index].message.role != "user":
        raise BranchError("Choose one of your own messages to go back to.")
    seen: set[str] = set()
    for entry in path[index:]:
        if entry.run_id is None or entry.run_id in seen:
            continue
        seen.add(entry.run_id)
        row = await store.artifact(f"turn-{entry.run_id}")
        if (
            row is not None
            and row.session_id == session_id
            and row.kind == "turn_checkpoint"
        ):
            return row
    return None


def undo_steps(metadata: dict[str, Any]) -> list[str]:
    """What each rollback of a turn replaced, the latest last. Undoing goes back
    through them one at a time.

    A turn can be rolled back twice, with work in between: one snapshot alone would
    lose either that work or the turn's.
    """

    if not metadata.get("rolled_back_at"):
        return []
    steps = metadata.get("undo_commits")
    if not isinstance(steps, list):
        steps = [metadata.get("undo_commit")]  # From before there was a list.
    return [step for step in steps if isinstance(step, str)]


def _with_steps(metadata: dict[str, Any], steps: list[str]) -> dict[str, Any]:
    kept = {
        name: value
        for name, value in metadata.items()
        if name not in {"rolled_back_at", "undo_commit", "undo_commits"}
    }
    if not steps:
        return kept
    return {
        **kept,
        "rolled_back_at": time.time(),
        "undo_commits": steps,
        "undo_commit": steps[-1],
    }


async def _record(
    store: SessionStore, checkpoint: ArtifactRow, metadata: dict[str, Any]
) -> None:
    await store.upsert_artifact(
        checkpoint.id,
        checkpoint.session_id,
        run_id=checkpoint.run_id,
        kind="turn_checkpoint",
        title=checkpoint.title,
        content="",
        metadata=metadata,
    )


async def roll_back(
    store: SessionStore, checkpoint: ArtifactRow, root: str, commit: str, data_dir: Path
) -> RollbackResult:
    """Put ``root`` back as the turn found it. The caller has the folder reserved.

    ``undo_commit`` of the answer is what undoing goes back to now, or None.
    """

    # As it is now: another rollback may have ended while this one waited.
    before = (await store.artifact(checkpoint.id) or checkpoint).metadata
    checkpoints = TurnCheckpoints(data_dir)
    undo = await checkpoints.save_for_undo(root, commit)
    # Written down before anything changes, so that whatever happens next, a closed
    # Flow included, what was there can be reached.
    steps = undo_steps(before)
    await _record(store, checkpoint, _with_steps(before, [*steps, undo]))
    try:
        result = await checkpoints.rollback(root, commit, undo=undo)
    except CheckpointError:
        await _record(store, checkpoint, before)
        raise
    if not result.restored and not result.removed:
        # Nothing changed, so there is nothing to go back to.
        await _record(store, checkpoint, before)
        return replace(result, undo_commit=steps[-1] if steps else None)
    return result


async def undo_roll_back(
    store: SessionStore, checkpoint: ArtifactRow, root: str, data_dir: Path
) -> RollbackResult:
    """Put back what the latest rollback of this turn replaced, as ``roll_back``."""

    before = (await store.artifact(checkpoint.id) or checkpoint).metadata
    steps = undo_steps(before)
    if not steps:
        raise NothingToUndoError(
            "This turn is not rolled back, so there is nothing to undo."
        )
    result = await TurnCheckpoints(data_dir).rollback(root, steps[-1])
    # With a file held open its content is still only there: it can be tried again.
    if not result.held:
        steps = steps[:-1]
        await _record(store, checkpoint, _with_steps(before, steps))
    return replace(result, undo_commit=steps[-1] if steps else None)


async def restore_checkpoint(
    store: SessionStore,
    session_id: str,
    checkpoint: ArtifactRow,
    data_dir: Path,
    *,
    wait_s: float = 0.0,
) -> RollbackResult:
    """Put the workspace back to ``checkpoint``, or raise why it cannot be."""

    session = await store.get_session(session_id)
    commit = checkpoint.metadata.get("commit")
    root = checkpoint.metadata.get("workspace")
    current = (session.workspace_snapshot or {}).get("path") if session else None
    if not isinstance(commit, str) or not isinstance(root, str) or root != current:
        raise CheckpointError(
            "This session now works in a different folder, so its files were left "
            "as they are."
        )
    key = await reserve_workspace(root, wait_s=wait_s)
    if key is None:
        raise CheckpointError(
            "Another session is working in this folder. Wait for it to finish, or "
            "stop it, then try again."
        )
    try:
        return await roll_back(store, checkpoint, root, commit, data_dir)
    finally:
        end_workspace_mutation(key)


__all__ = [
    "NothingToUndoError",
    "checkpoint_to_restore",
    "restore_checkpoint",
    "roll_back",
    "undo_roll_back",
    "undo_steps",
]
