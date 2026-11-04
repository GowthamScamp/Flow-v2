"""Going back to a prompt: files, conversation, or both, and nothing lost either way."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import pytest
from fastapi import HTTPException

from app.agent.events import ChatMessage
from app.api_code import _reserve_turn
from app.checkpoints import CheckpointError, TurnCheckpoints, git_available
from app.memory.db import SessionStore
from app.memory.tree import BranchError
from app.rewind import checkpoint_to_restore, restore_checkpoint
from app.run_registry import (
    begin_workspace_mutation,
    end_workspace_mutation,
    register_session_run,
)

pytestmark = pytest.mark.skipif(not git_available(), reason="git is not installed")


async def _conversation(
    tmp_path: Path,
) -> tuple[SessionStore, str, Path, dict[str, int], list[str]]:
    """Two turns: the first only talks, and the second changes a file."""

    store = SessionStore(tmp_path / "flow.db")
    workspace = tmp_path / "project"
    workspace.mkdir()
    (workspace / "a.txt").write_text("first\n", encoding="utf-8")
    session_id = await store.create_session(
        "coding", "t", workspace_snapshot={"path": str(workspace)}
    )
    runs = ["run-one", "run-two"]
    for run in runs:
        await store.create_run(session_id, run, f"turn-{run}")
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="just a question"),
            ChatMessage(role="assistant", content="answer"),
        ],
        run_id=runs[0],
    )
    await store.append_many(
        session_id, [ChatMessage(role="user", content="change it")], run_id=runs[1]
    )
    checkpoints = TurnCheckpoints(tmp_path / "data")
    commit = await checkpoints.snapshot(str(workspace), "before")
    await store.upsert_artifact(
        f"turn-{runs[1]}",
        session_id,
        run_id=runs[1],
        kind="turn_checkpoint",
        title="change it",
        content="",
        metadata={"commit": commit, "workspace": str(workspace)},
    )
    (workspace / "a.txt").write_text("second\n", encoding="utf-8")
    (workspace / "new.txt").write_text("new\n", encoding="utf-8")
    await store.append_many(
        session_id, [ChatMessage(role="assistant", content="done")], run_id=runs[1]
    )
    seqs = {str(e.message.content): e.seq for e in await store.path(session_id)}
    return store, session_id, workspace, seqs, runs


@pytest.mark.asyncio
async def test_the_first_snapshot_after_a_prompt_is_the_one_to_restore(
    tmp_path: Path,
) -> None:
    store, session, _, seqs, runs = await _conversation(tmp_path)

    # The first turn took no snapshot, so going back to it means the second's.
    for prompt in ("just a question", "change it"):
        row = await checkpoint_to_restore(store, session, seqs[prompt])
        assert row is not None
        assert row.run_id == runs[1]


@pytest.mark.asyncio
async def test_only_a_prompt_on_the_branch_can_be_gone_back_to(tmp_path: Path) -> None:
    store, session, _, seqs, _ = await _conversation(tmp_path)

    with pytest.raises(BranchError):
        await checkpoint_to_restore(store, session, seqs["answer"])
    with pytest.raises(BranchError):
        await checkpoint_to_restore(store, session, 9_999)


@pytest.mark.asyncio
async def test_restoring_puts_the_files_back_and_marks_the_turn(tmp_path: Path) -> None:
    store, session, workspace, seqs, _ = await _conversation(tmp_path)
    row = await checkpoint_to_restore(store, session, seqs["change it"])
    assert row is not None

    await restore_checkpoint(store, session, row, tmp_path / "data")

    assert (workspace / "a.txt").read_text(encoding="utf-8") == "first\n"
    assert not (workspace / "new.txt").exists()
    marked = await store.artifact(row.id)
    assert marked is not None
    assert marked.metadata["rolled_back_at"]
    assert marked.metadata["undo_commit"]


@pytest.mark.asyncio
async def test_a_busy_workspace_refuses_and_changes_nothing(tmp_path: Path) -> None:
    store, session, workspace, seqs, _ = await _conversation(tmp_path)
    row = await checkpoint_to_restore(store, session, seqs["change it"])
    assert row is not None
    key = begin_workspace_mutation(workspace)
    assert key is not None
    try:
        with pytest.raises(CheckpointError):
            await restore_checkpoint(store, session, row, tmp_path / "data")
    finally:
        end_workspace_mutation(key)
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "second\n"


@pytest.mark.asyncio
async def test_a_rewind_outlasts_a_preview_still_finishing(tmp_path: Path) -> None:
    store, session, workspace, seqs, _ = await _conversation(tmp_path)
    row = await checkpoint_to_restore(store, session, seqs["change it"])
    assert row is not None
    preview = begin_workspace_mutation(workspace)
    assert preview is not None
    asyncio.get_running_loop().call_later(0.1, end_workspace_mutation, preview)

    await restore_checkpoint(store, session, row, tmp_path / "data", wait_s=5.0)

    assert (workspace / "a.txt").read_text(encoding="utf-8") == "first\n"


@pytest.mark.asyncio
async def test_a_preview_waits_for_another_preview(tmp_path: Path) -> None:
    """Two at the same moment are not "another run": the second just comes second."""

    store, session, workspace, _, runs = await _conversation(tmp_path)
    first = begin_workspace_mutation(workspace)
    assert first is not None
    asyncio.get_running_loop().call_later(0.1, end_workspace_mutation, first)

    *_, key = await _reserve_turn(store, session, runs[1], wait_s=5.0)

    end_workspace_mutation(key)


@pytest.mark.asyncio
async def test_a_preview_gives_up_on_a_reservation_that_does_not_end(
    tmp_path: Path,
) -> None:
    store, session, workspace, _, runs = await _conversation(tmp_path)
    held = begin_workspace_mutation(workspace)
    assert held is not None
    try:
        with pytest.raises(HTTPException) as refused:
            await _reserve_turn(store, session, runs[1], wait_s=0.1)
    finally:
        end_workspace_mutation(held)
    assert refused.value.status_code == 409


@pytest.mark.asyncio
async def test_rolling_back_never_waits(tmp_path: Path) -> None:
    store, session, workspace, _, runs = await _conversation(tmp_path)
    held = begin_workspace_mutation(workspace)
    assert held is not None
    try:
        with pytest.raises(HTTPException) as refused:
            await _reserve_turn(store, session, runs[1])
    finally:
        end_workspace_mutation(held)
    assert refused.value.status_code == 409


@pytest.mark.asyncio
async def test_a_run_in_the_workspace_refuses_a_preview_at_once(tmp_path: Path) -> None:
    store, session, workspace, _, runs = await _conversation(tmp_path)
    release = asyncio.Event()
    other_run = asyncio.create_task(release.wait())
    register_session_run("another", other_run, workspace_root=workspace)
    started = time.monotonic()
    try:
        with pytest.raises(HTTPException) as refused:
            await _reserve_turn(store, session, runs[1], wait_s=30.0)
    finally:
        release.set()
        await other_run
    assert refused.value.status_code == 409
    assert time.monotonic() - started < 5.0


@pytest.mark.asyncio
async def test_going_back_keeps_what_came_after_as_another_version(
    tmp_path: Path,
) -> None:
    store, session, _, seqs, runs = await _conversation(tmp_path)

    path = await store.begin_branch(session, seqs["change it"])
    assert [e.message.content for e in path] == ["just a question", "answer"]

    await store.append_many(
        session, [ChatMessage(role="user", content="another way")], run_id=runs[1]
    )
    after = await store.path(session)
    assert [e.message.content for e in after] == [
        "just a question",
        "answer",
        "another way",
    ]
    assert after[-1].branch_count == 2

    # The first version is still there to go back to.
    restored = await store.select_branch(session, seqs["done"])
    assert restored[-1].message.content == "done"


@pytest.mark.asyncio
async def test_going_back_to_the_first_prompt_empties_the_conversation(
    tmp_path: Path,
) -> None:
    store, session, _, seqs, _ = await _conversation(tmp_path)

    assert await store.begin_branch(session, seqs["just a question"]) == []
