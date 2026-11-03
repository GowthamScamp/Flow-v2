from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.run_registry import (
    active_session_run_id,
    begin_workspace_mutation,
    cancel_session_run,
    end_workspace_mutation,
    register_session_run,
    resolve_session_approval,
    session_run_active,
    shutdown_session_runs,
    workspace_run_active,
)
from app.tools.code.diff import FileSnapshot, content_hash, record_file_checkpoint


@pytest.mark.asyncio
async def test_checkpoint_accepts_a_future_returning_persistence_callback():
    recorded = []
    pending = asyncio.get_running_loop().create_future()

    def record(change):
        recorded.append(change)
        asyncio.get_running_loop().call_soon(pending.set_result, None)
        return pending

    context = SimpleNamespace(
        record_file_change=record, current_tool_call_id="future-tool"
    )
    warning = await record_file_checkpoint(
        context,
        path="file.txt",
        before=FileSnapshot(True, "before", content_hash("before")),
        after_content="after",
        after_sha256=content_hash("after"),
    )
    assert warning is None
    assert pending.done()
    assert recorded[0]["after_sha256"] == content_hash("after")


@pytest.mark.asyncio
async def test_landed_write_finishes_checkpoint_before_cancellation_propagates():
    started = asyncio.Event()
    release = asyncio.Event()
    completed = asyncio.Event()

    async def record(_change):
        started.set()
        await release.wait()
        completed.set()

    context = SimpleNamespace(
        record_file_change=record,
        current_tool_call_id="tool-1",
    )
    task = asyncio.create_task(
        record_file_checkpoint(
            context,
            path="file.txt",
            before=FileSnapshot(True, "before", content_hash("before")),
            after_content="after",
            after_sha256=content_hash("after"),
        )
    )
    await started.wait()
    task.cancel()
    release.set()

    with pytest.raises(asyncio.CancelledError):
        await task
    assert completed.is_set()


@pytest.mark.asyncio
async def test_workspace_mutation_reservation_excludes_agent_runs():
    release = asyncio.Event()

    async def run():
        await release.wait()

    root = Path.cwd()
    task = asyncio.create_task(run())
    register_session_run("checkpoint-session", task, workspace_root=root)
    assert session_run_active("checkpoint-session")
    assert workspace_run_active(root)
    assert begin_workspace_mutation(root) is None

    release.set()
    await task
    await asyncio.sleep(0)
    reservation = begin_workspace_mutation(root)
    assert reservation is not None
    try:
        competing = asyncio.create_task(asyncio.sleep(0))
        with pytest.raises(RuntimeError, match="workspace"):
            register_session_run(
                "competing-session",
                competing,
                workspace_root=root,
            )
        competing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await competing
    finally:
        end_workspace_mutation(reservation)


@pytest.mark.asyncio
async def test_reconnected_controls_reach_the_registered_run():
    release = asyncio.Event()
    approvals: list[tuple[str, bool, str | None]] = []
    cancelled = False

    async def run():
        await release.wait()

    def cancel():
        nonlocal cancelled
        cancelled = True
        release.set()

    task = asyncio.create_task(run())
    register_session_run(
        "reattach-session",
        task,
        cancel=cancel,
        approval=lambda approval_id, approved, edited, remember, _always, _note: (
            approvals.append((approval_id, approved, edited, remember))
        ),
        run_id="reserved-run",
    )

    assert active_session_run_id("reattach-session") == "reserved-run"
    assert resolve_session_approval("reattach-session", "approval-1", True, "edited")
    assert approvals == [("approval-1", True, "edited", False)]
    assert cancel_session_run("reattach-session")
    await task
    assert cancelled


@pytest.mark.asyncio
async def test_shutdown_reaps_all_registered_runs():
    started = asyncio.Event()

    async def run():
        started.set()
        await asyncio.Event().wait()

    task = asyncio.create_task(run())
    register_session_run("shutdown-session", task)
    await started.wait()

    await shutdown_session_runs(grace_seconds=0.1)

    assert task.done()
    assert not session_run_active("shutdown-session")
