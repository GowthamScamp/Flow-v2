"""Code-mode REST: turn rollback, undoing one, and the turn list behind them.

Mounted under ``/api/v1`` with the same bearer-token dependency as the rest.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi import Path as ApiPath

from . import config as config_module
from .auth import require_http_auth
from .checkpoints import CheckpointError, RollbackPreview, TurnCheckpoints
from .memory.db import ArtifactRow, SessionStore
from .memory.tree import BranchError
from .rewind import checkpoint_to_restore
from .run_registry import (
    SHORT_RESERVATION_WAIT_S,
    end_workspace_mutation,
    reserve_workspace,
    session_run_active,
)

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_http_auth)])


def _store() -> SessionStore:
    return SessionStore(config_module.config.db_path)


async def _reserve_turn(
    store: SessionStore, session_id: str, run_id: str, *, wait_s: float = 0.0
) -> tuple[ArtifactRow, str, str, str]:
    """A turn's checkpoint, with the workspace reserved until the caller ends it.

    A run owning the workspace always refuses. ``wait_s`` only outlasts another
    short reservation, such as a preview that opened at the same moment.
    """

    session = await store.get_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    checkpoint = await store.artifact(f"turn-{run_id}")
    if (
        checkpoint is None
        or checkpoint.session_id != session_id
        or checkpoint.kind != "turn_checkpoint"
    ):
        raise HTTPException(status_code=404, detail={"code": "checkpoint_not_found"})
    commit = checkpoint.metadata.get("commit")
    root = checkpoint.metadata.get("workspace")
    current_root = (session.workspace_snapshot or {}).get("path")
    if not isinstance(commit, str) or not isinstance(root, str) or root != current_root:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "checkpoint_workspace_changed",
                "message": "This session now works in a different folder, so this "
                "turn's changes cannot be undone here. Move it back to that folder "
                "first.",
            },
        )
    if session_run_active(session_id):
        raise HTTPException(
            status_code=409,
            detail={"code": "session_busy", "message": "Stop the current run first."},
        )
    key = await reserve_workspace(root, wait_s=wait_s)
    if key is None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "workspace_busy",
                "message": "Another run is changing files in this folder. Wait for "
                "it to finish, or stop it, then try again.",
            },
        )
    return checkpoint, commit, root, key


def _undo_commit(checkpoint: ArtifactRow) -> str:
    """The snapshot of what the latest rollback of this turn replaced."""

    commit = checkpoint.metadata.get("undo_commit")
    if not checkpoint.metadata.get("rolled_back_at") or not isinstance(commit, str):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "nothing_to_undo",
                "message": "This turn is not rolled back, so there is nothing to undo.",
            },
        )
    return commit


async def _preview(root: str, commit: str, after: object) -> dict[str, Any]:
    try:
        preview: RollbackPreview = await TurnCheckpoints(
            config_module.config.data_dir
        ).preview(root, commit, after_commit=after if isinstance(after, str) else None)
    except CheckpointError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "preview_failed", "message": str(exc)}
        ) from exc
    return {
        "restore": preview.restore,
        "remove": preview.remove,
        "changed_since": preview.changed_since,
        "left_out": preview.left_out,
    }


@router.get("/sessions/{session_id}/turns")
async def turns(
    session_id: str = ApiPath(min_length=1, max_length=64),
) -> dict[str, Any]:
    """Every turn in this session that can be rolled back, newest first."""

    store = _store()
    if await store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    rows = [
        row
        for row in await store.artifacts(session_id, limit=500)
        if row.kind == "turn_checkpoint"
    ]
    rows.sort(key=lambda row: row.created_at, reverse=True)
    return {
        "turns": [
            {
                "run_id": row.run_id,
                "title": row.title,
                "created_at": row.created_at,
                "rolled_back": bool(row.metadata.get("rolled_back_at")),
            }
            for row in rows
        ]
    }


@router.get("/sessions/{session_id}/turns/{run_id}/rollback-preview")
async def preview_rollback(
    session_id: str = ApiPath(min_length=1, max_length=64),
    run_id: str = ApiPath(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict[str, Any]:
    """What rolling this turn back would change, without changing it."""

    store = _store()
    checkpoint, commit, root, key = await _reserve_turn(
        store, session_id, run_id, wait_s=SHORT_RESERVATION_WAIT_S
    )
    try:
        return await _preview(root, commit, checkpoint.metadata.get("after_commit"))
    finally:
        end_workspace_mutation(key)


@router.get("/sessions/{session_id}/rewind-preview")
async def preview_rewind(
    session_id: str = ApiPath(min_length=1, max_length=64),
    seq: int = Query(ge=0),
) -> dict[str, Any]:
    """What going back to this prompt would change in the workspace, if anything."""

    store = _store()
    if await store.get_session(session_id) is None:
        raise HTTPException(status_code=404, detail={"code": "session_not_found"})
    try:
        checkpoint = await checkpoint_to_restore(store, session_id, seq)
    except BranchError as exc:
        raise HTTPException(
            status_code=404, detail={"code": "message_not_found", "message": str(exc)}
        ) from exc
    if checkpoint is None or checkpoint.run_id is None:
        return {"restore": [], "remove": [], "changed_since": [], "left_out": []}
    return await preview_rollback(session_id, checkpoint.run_id)


@router.post("/sessions/{session_id}/turns/{run_id}/rollback")
async def rollback_turn(
    session_id: str = ApiPath(min_length=1, max_length=64),
    run_id: str = ApiPath(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict[str, Any]:
    """Put the workspace back as it was before this turn, in one step.

    Covers edits, files created or deleted, and side effects of commands the
    turn ran. Refused while a run owns the workspace. The state being replaced
    is snapshotted first, so the rollback can be undone.
    """

    store = _store()
    checkpoint, commit, root, key = await _reserve_turn(store, session_id, run_id)
    try:
        result = await TurnCheckpoints(config_module.config.data_dir).rollback(
            root, commit
        )
    except CheckpointError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "rollback_failed", "message": str(exc)}
        ) from exc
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
    return {
        "status": "rolled_back",
        "run_id": run_id,
        "restored": result.restored,
        "removed": result.removed,
        "skipped": result.skipped,
        "left_out": result.left_out,
        "undo_commit": result.undo_commit,
    }


@router.get("/sessions/{session_id}/turns/{run_id}/undo-rollback-preview")
async def preview_undo_rollback(
    session_id: str = ApiPath(min_length=1, max_length=64),
    run_id: str = ApiPath(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict[str, Any]:
    """What undoing this turn's rollback would change, without changing it."""

    store = _store()
    checkpoint, commit, root, key = await _reserve_turn(
        store, session_id, run_id, wait_s=SHORT_RESERVATION_WAIT_S
    )
    try:
        # The rollback left the folder as ``commit`` has it: what differs from that
        # was changed since, and undoing would lose it.
        return await _preview(root, _undo_commit(checkpoint), commit)
    finally:
        end_workspace_mutation(key)


@router.post("/sessions/{session_id}/turns/{run_id}/undo-rollback")
async def undo_rollback(
    session_id: str = ApiPath(min_length=1, max_length=64),
    run_id: str = ApiPath(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"),
) -> dict[str, Any]:
    """Put back what rolling this turn back replaced. The turn can then be rolled
    back again."""

    store = _store()
    checkpoint, _commit, root, key = await _reserve_turn(store, session_id, run_id)
    try:
        result = await TurnCheckpoints(config_module.config.data_dir).rollback(
            root, _undo_commit(checkpoint)
        )
    except CheckpointError as exc:
        raise HTTPException(
            status_code=409, detail={"code": "undo_failed", "message": str(exc)}
        ) from exc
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
            name: value
            for name, value in checkpoint.metadata.items()
            if name not in {"rolled_back_at", "undo_commit"}
        },
    )
    return {
        "status": "rollback_undone",
        "run_id": run_id,
        "restored": result.restored,
        "removed": result.removed,
        "skipped": result.skipped,
        "left_out": result.left_out,
    }


__all__ = ["router"]
