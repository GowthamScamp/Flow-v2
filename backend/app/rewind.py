"""Going back to one of a conversation's prompts: its files, its messages, or both.

Nothing is deleted. The messages stay as another version of the conversation, once
the next prompt is sent, and restoring files takes a snapshot of what it replaces.
"""

from __future__ import annotations

import time
from pathlib import Path

from .checkpoints import CheckpointError, RollbackResult, TurnCheckpoints
from .memory.db import ArtifactRow, SessionStore
from .memory.tree import BranchError
from .run_registry import end_workspace_mutation, reserve_workspace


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
        result = await TurnCheckpoints(data_dir).rollback(root, commit)
    finally:
        end_workspace_mutation(key)
    await store.upsert_artifact(
        checkpoint.id,
        session_id,
        run_id=checkpoint.run_id,
        kind="turn_checkpoint",
        title=checkpoint.title,
        content="",
        metadata={
            **checkpoint.metadata,
            "rolled_back_at": time.time(),
            "undo_commit": result.undo_commit,
        },
    )
    return result


__all__ = ["checkpoint_to_restore", "restore_checkpoint"]
