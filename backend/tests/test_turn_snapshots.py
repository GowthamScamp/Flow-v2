"""Snapshots taken only when needed, kept within limits, and undone exactly.

The whole workspace was snapshotted before every turn, plain questions included, which
could delay the first token by up to two minutes. Nothing limited file size or how many
were kept, so disk use only grew. Two runs could edit one folder at the same time.
"""

from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Any

import pytest

from app import checkpoints as checkpoints_module
from app.checkpoints import CheckpointError, TurnCheckpoints, git_available
from app.run_registry import (
    WorkspaceBusyError,
    cancel_session_run,
    register_session_run,
)
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ToolContext
from app.tools.code.edit_file import EditFileTool
from app.tools.code.policy import command_only_reads
from app.tools.code.read_file import ReadFileTool
from app.tools.code.run_command import RunCommandTool
from app.tools.code.write_file import WriteFileTool
from app.tools.registry import ToolRegistry
from app.ws import _folder_held_by_run

needs_git = pytest.mark.skipif(not git_available(), reason="git is not installed")


async def _idle() -> None:
    await asyncio.sleep(30)


@pytest.mark.asyncio
async def test_a_second_run_in_the_same_folder_is_refused(tmp_path: Path) -> None:
    first = asyncio.create_task(_idle())
    second = asyncio.create_task(_idle())
    elsewhere = asyncio.create_task(_idle())
    nowhere = asyncio.create_task(_idle())
    try:
        register_session_run("one", first, workspace_root=tmp_path)
        with pytest.raises(WorkspaceBusyError, match="Another conversation"):
            register_session_run("two", second, workspace_root=tmp_path)
        # A different spelling of the same folder is the same folder.
        with pytest.raises(WorkspaceBusyError):
            register_session_run("two", second, workspace_root=tmp_path / "x" / "..")
        register_session_run("three", elsewhere, workspace_root=tmp_path / "other")
        register_session_run("four", nowhere, workspace_root=None)
    finally:
        for name in ("one", "three", "four"):
            cancel_session_run(name)
        for task in (first, second, elsewhere, nowhere):
            task.cancel()
        await asyncio.gather(first, second, elsewhere, nowhere, return_exceptions=True)


def test_only_a_coding_run_keeps_its_folder() -> None:
    assert _folder_held_by_run("coding", "C:/work") == "C:/work"
    assert _folder_held_by_run("coding", None) is None
    # They have the selected workspace on record, and never touch it (B-178).
    assert _folder_held_by_run("chat", "C:/work") is None
    assert _folder_held_by_run("research", "C:/work") is None


@pytest.mark.asyncio
async def test_the_folder_is_free_again_once_the_run_ends(tmp_path: Path) -> None:
    first = asyncio.create_task(asyncio.sleep(0))
    register_session_run("done", first, workspace_root=tmp_path)
    await first
    await asyncio.sleep(0)
    second = asyncio.create_task(_idle())
    try:
        register_session_run("next", second, workspace_root=tmp_path)
    finally:
        cancel_session_run("next")
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)


class _Changes:
    """A ``before_change`` hook that notes what the workspace held when called."""

    def __init__(self, target: Path | None = None) -> None:
        self.target = target
        self.calls = 0
        self.held: list[str | None] = []

    async def __call__(self, _path: str | None = None) -> None:
        self.calls += 1
        if self.target is not None:
            self.held.append(
                self.target.read_text(encoding="utf-8")
                if self.target.exists()
                else None
            )


async def _yes(_request: object) -> ApprovalDecision:
    return ApprovalDecision.approve()


async def _no(_request: object) -> ApprovalDecision:
    return ApprovalDecision.reject()


def _ctx(tmp_path: Path, hook: _Changes, approve: Any = _yes) -> ToolContext:
    return ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.FULL,
        approve=approve,
        before_change=hook,
    )


@pytest.mark.asyncio
async def test_the_hook_runs_before_a_new_file_lands(tmp_path: Path) -> None:
    hook = _Changes(tmp_path / "a.txt")
    result = await WriteFileTool().execute(
        {"file_path": "a.txt", "content": "new"}, _ctx(tmp_path, hook)
    )
    assert result.ok, result.error
    assert hook.held == [None]


@pytest.mark.asyncio
async def test_the_hook_runs_before_an_edit_lands(tmp_path: Path) -> None:
    target = tmp_path / "a.txt"
    target.write_text("old", encoding="utf-8")
    hook = _Changes(target)
    result = await EditFileTool().execute(
        {"file_path": "a.txt", "old_string": "old", "new_string": "new"},
        _ctx(tmp_path, hook),
    )
    assert result.ok, result.error
    assert hook.held == ["old"]


@pytest.mark.asyncio
async def test_a_refused_change_takes_no_snapshot(tmp_path: Path) -> None:
    hook = _Changes()
    ctx = _ctx(tmp_path, hook, approve=_no)
    ctx.approval_mode = ApprovalMode.AUTO
    ctx.confirm_writes = True
    result = await WriteFileTool().execute(
        {"file_path": "a.txt", "content": "new"}, ctx
    )
    assert not result.ok
    assert hook.calls == 0


@pytest.mark.asyncio
async def test_reading_takes_no_snapshot(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    hook = _Changes()
    ctx = _ctx(tmp_path, hook)
    assert (await ReadFileTool().execute({"file_path": "a.txt"}, ctx)).ok
    assert hook.calls == 0


@pytest.mark.parametrize(
    ("command", "calls"),
    [
        ("echo hi > out.txt", 1),
        ("python -c \"print('x')\"", 1),
        ("echo hi", 0),
        ("ls", 0),
        ("cat a.txt", 0),
    ],
)
@pytest.mark.asyncio
async def test_a_command_takes_a_snapshot_unless_it_only_reads(
    tmp_path: Path, command: str, calls: int
) -> None:
    (tmp_path / "a.txt").write_text("hello", encoding="utf-8")
    hook = _Changes()
    await RunCommandTool().execute({"command": command}, _ctx(tmp_path, hook))
    assert hook.calls == calls


@pytest.mark.parametrize(
    ("command", "reads"),
    [
        ("git status", True),
        ("git log --oneline -5", True),
        ("ls -la && pwd", True),
        ("cat a.py | head -5", True),
        ("grep -n x a.py", True),
        ("echo x > out.txt", False),
        ("cat a.py > b.py", False),
        ("cat a.py >> b.py", False),
        ("pytest", False),
        ("git commit -m x", False),
        ("rm a.py", False),
    ],
)
def test_what_only_reads(tmp_path: Path, command: str, reads: bool) -> None:
    assert command_only_reads(command, workspace=tmp_path) is reads


@pytest.mark.asyncio
async def test_a_slow_snapshot_does_not_use_up_the_tools_time(tmp_path: Path) -> None:
    class Slow(_Changes):
        async def __call__(self, _path: str | None = None) -> None:
            await asyncio.sleep(0.3)

    ctx = _ctx(tmp_path, Slow())
    ctx.tool_timeout_seconds = 0.1
    registry = ToolRegistry(ctx)
    registry.register(WriteFileTool())
    result = await registry.dispatch(
        "write_file", '{"file_path": "a.txt", "content": "new"}'
    )
    assert result.ok, result.error
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "new"


@needs_git
@pytest.mark.asyncio
async def test_a_large_file_stays_out_and_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "small.txt").write_text("small", encoding="utf-8")
    (workspace / "big.bin").write_bytes(b"x" * 2_000)
    store = TurnCheckpoints(tmp_path / "data")

    commit = await store.snapshot(workspace, "before")

    assert store.skipped_large == ["big.bin"]
    listed = store._run(workspace, "ls-tree", "-r", "--name-only", commit)
    assert "small.txt" in listed
    assert "big.bin" not in listed


@needs_git
@pytest.mark.asyncio
async def test_a_large_file_is_not_deleted_by_a_rollback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "a.txt").write_text("before", encoding="utf-8")
    store = TurnCheckpoints(tmp_path / "data")
    commit = await store.snapshot(workspace, "before")
    (workspace / "a.txt").write_text("after", encoding="utf-8")
    (workspace / "big.bin").write_bytes(b"x" * 2_000)

    await store.rollback(workspace, commit)

    assert (workspace / "a.txt").read_text(encoding="utf-8") == "before"
    assert (workspace / "big.bin").exists()


@needs_git
@pytest.mark.asyncio
async def test_old_snapshots_are_pruned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOTS", 3)
    workspace = tmp_path / "work"
    workspace.mkdir()
    store = TurnCheckpoints(tmp_path / "data")
    commits = []
    for number in range(6):
        (workspace / "a.txt").write_text(str(number), encoding="utf-8")
        commits.append(await store.snapshot(workspace, f"run {number}"))
    (workspace / "a.txt").write_text("later", encoding="utf-8")

    # The newest can still be returned to.
    await store.rollback(workspace, commits[-1])
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "5"
    # The oldest says so plainly.
    with pytest.raises(CheckpointError, match="no longer kept"):
        await store.rollback(workspace, commits[0])


@needs_git
@pytest.mark.asyncio
async def test_a_snapshot_from_before_this_version_can_still_be_rolled_back(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "a.txt").write_text("before", encoding="utf-8")
    store = TurnCheckpoints(tmp_path / "data")
    store._ensure_repo(workspace)
    store._run(workspace, "add", "--all")
    store._run(workspace, "commit", "--quiet", "--no-verify", "-m", "old style")
    commit = store._run(workspace, "rev-parse", "HEAD").strip()
    (workspace / "a.txt").write_text("after", encoding="utf-8")

    await store.rollback(workspace, commit)

    assert (workspace / "a.txt").read_text(encoding="utf-8") == "before"


@needs_git
@pytest.mark.asyncio
async def test_the_preview_says_what_would_change_and_changes_nothing(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "edited.txt").write_text("before", encoding="utf-8")
    (workspace / "deleted.txt").write_text("before", encoding="utf-8")
    store = TurnCheckpoints(tmp_path / "data")
    commit = await store.snapshot(workspace, "before")
    (workspace / "edited.txt").write_text("after", encoding="utf-8")
    (workspace / "deleted.txt").unlink()
    (workspace / "created.txt").write_text("after", encoding="utf-8")

    preview = await store.preview(workspace, commit)

    assert sorted(preview.restore) == ["deleted.txt", "edited.txt"]
    assert preview.remove == ["created.txt"]
    assert preview.changed_since == []
    assert (workspace / "edited.txt").read_text(encoding="utf-8") == "after"
    assert (workspace / "created.txt").exists()
    assert not (workspace / "deleted.txt").exists()


@needs_git
@pytest.mark.asyncio
async def test_the_preview_warns_about_edits_made_after_the_turn(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "work"
    workspace.mkdir()
    (workspace / "agent.txt").write_text("before", encoding="utf-8")
    (workspace / "mine.txt").write_text("before", encoding="utf-8")
    store = TurnCheckpoints(tmp_path / "data")
    before = await store.snapshot(workspace, "before")
    (workspace / "agent.txt").write_text("agent", encoding="utf-8")
    after = await store.snapshot(workspace, "after")
    (workspace / "mine.txt").write_text("my own edit", encoding="utf-8")

    preview = await store.preview(workspace, before, after_commit=after)

    assert preview.changed_since == ["mine.txt"]
    assert sorted(preview.restore) == ["agent.txt", "mine.txt"]


def _tree(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _random_change(rng: random.Random, root: Path) -> None:
    """One edit a turn might make: add, change, delete or move a file."""

    files = [path for path in root.rglob("*") if path.is_file()]
    action = rng.choice(["add", "add", "change", "change", "delete", "move", "binary"])
    if action in {"change", "delete", "move"} and not files:
        action = "add"
    if action == "add":
        folder = root / rng.choice(["", "src", "src/deep", "docs", "with space", "ünï"])
        folder.mkdir(parents=True, exist_ok=True)
        ending = rng.choice(["\n", "\r\n"])
        (folder / f"f{rng.randrange(1_000)}.txt").write_bytes(
            ending.join(f"line {rng.random()}" for _ in range(5)).encode()
        )
    elif action == "binary":
        (root / f"b{rng.randrange(1_000)}.bin").write_bytes(rng.randbytes(500))
    elif action == "change":
        rng.choice(files).write_bytes(f"changed {rng.random()}\n".encode())
    elif action == "delete":
        rng.choice(files).unlink()
    else:
        source = rng.choice(files)
        source.rename(source.with_name(f"moved{rng.randrange(1_000)}{source.suffix}"))


@needs_git
@pytest.mark.parametrize("seed", range(12))
@pytest.mark.asyncio
async def test_a_rollback_restores_the_exact_tree(tmp_path: Path, seed: int) -> None:
    # The plan's exit test for this phase, on randomized changes.
    rng = random.Random(seed)
    workspace = tmp_path / "work"
    workspace.mkdir()
    for _ in range(rng.randrange(1, 12)):
        _random_change(rng, workspace)
    expected = _tree(workspace)
    store = TurnCheckpoints(tmp_path / "data")
    commit = await store.snapshot(workspace, "before")

    for _ in range(rng.randrange(1, 15)):
        _random_change(rng, workspace)

    result = await store.rollback(workspace, commit)
    assert _tree(workspace) == expected
    assert result.skipped == []
    assert result.undo_commit is not None
