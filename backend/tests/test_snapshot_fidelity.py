"""A rollback gives back exactly the bytes that were there, crash or no crash."""

from __future__ import annotations

import os
import subprocess
import time
from pathlib import Path

import pytest

from app.checkpoints import CheckpointError, TurnCheckpoints, git_available

pytestmark = pytest.mark.skipif(not git_available(), reason="git is not installed")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir()
    return workspace


def _git(folder: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)


def _project(folder: Path) -> None:
    """A repository of its own, with everything in ``folder`` committed."""

    _git(folder, "init", "-q")
    _git(folder, "add", "-A")
    who = ("-c", "user.name=n", "-c", "user.email=n@example.com")
    _git(folder, *who, "commit", "-qm", "x")


@pytest.mark.asyncio
async def test_line_endings_survive_the_projects_own_attributes(
    tmp_path: Path, folder: Path
) -> None:
    # Most repositories have this line. Git then stores LF and, on Windows,
    # writes CRLF back, so a rollback rewrote every line of an LF file.
    (folder / ".gitattributes").write_bytes(b"* text=auto\n")
    before = {"lf.txt": b"one\ntwo\n", "crlf.txt": b"one\r\ntwo\r\n"}
    for name, content in before.items():
        (folder / name).write_bytes(content)
    checkpoints = TurnCheckpoints(tmp_path / "data")
    commit = await checkpoints.snapshot(folder, "before")
    for name in before:
        (folder / name).write_bytes(b"changed")

    result = await checkpoints.rollback(folder, commit)

    assert result.restored == 2
    assert {name: (folder / name).read_bytes() for name in before} == before


@pytest.mark.asyncio
async def test_a_snapshot_cut_short_does_not_stop_later_ones(
    tmp_path: Path, folder: Path
) -> None:
    (folder / "a.txt").write_text("one", encoding="utf-8")
    checkpoints = TurnCheckpoints(tmp_path / "data")
    first = await checkpoints.snapshot(folder, "first")
    lock = checkpoints._git_dir(folder) / "index.lock"
    lock.write_bytes(b"")
    long_ago = time.time() - 3_600
    os.utime(lock, (long_ago, long_ago))
    (folder / "a.txt").write_text("two", encoding="utf-8")

    second = await checkpoints.snapshot(folder, "second")

    changes = await checkpoints.changes(folder, first, second)
    assert [change.path for change in changes] == ["a.txt"]


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt", reason="Windows holds an open file")
async def test_a_lock_still_in_use_is_left_alone(tmp_path: Path, folder: Path) -> None:
    (folder / "a.txt").write_text("one", encoding="utf-8")
    checkpoints = TurnCheckpoints(tmp_path / "data")
    await checkpoints.snapshot(folder, "first")
    lock = checkpoints._git_dir(folder) / "index.lock"
    with lock.open("wb"), pytest.raises(CheckpointError, match="has not finished"):
        await checkpoints.snapshot(folder, "second")
    assert lock.exists()


@pytest.mark.asyncio
async def test_a_snapshot_runs_nothing_a_nested_project_names(
    tmp_path: Path,
) -> None:
    # Git looked into a project inside the project with that one's own settings,
    # whose filter can be any program. Such settings come with a shared folder.
    workspace = tmp_path / "ws"
    nested = workspace / "lib"
    nested.mkdir(parents=True)
    ran = tmp_path / "ran"
    (workspace / "a.txt").write_text("one", encoding="utf-8")
    (nested / "f.txt").write_text("first", encoding="utf-8")
    (nested / ".gitattributes").write_text("* filter=own\n", encoding="utf-8")
    _project(nested)
    program = f"sh -c 'echo ran >> \"{ran.as_posix()}\"; cat'"
    _git(nested, "config", "filter.own.clean", program)
    checkpoints = TurnCheckpoints(tmp_path / "data")

    before = await checkpoints.snapshot(workspace, "before")
    (workspace / "a.txt").write_text("two", encoding="utf-8")
    (nested / "f.txt").write_text("later", encoding="utf-8")
    after = await checkpoints.snapshot(workspace, "after")
    changed = await checkpoints.changes(workspace, before, after)
    await checkpoints.rollback(workspace, before)

    assert not ran.exists()
    assert [change.path for change in changed] == ["a.txt"]
    assert (workspace / "a.txt").read_text(encoding="utf-8") == "one"
    assert (nested / "f.txt").read_text(encoding="utf-8") == "later"


@pytest.mark.asyncio
async def test_a_folder_that_replaces_a_nested_project_is_followed(
    tmp_path: Path,
) -> None:
    workspace = tmp_path / "ws"
    nested = workspace / "lib"
    nested.mkdir(parents=True)
    (nested / "f.txt").write_text("first", encoding="utf-8")
    _project(nested)
    checkpoints = TurnCheckpoints(tmp_path / "data")
    await checkpoints.snapshot(workspace, "with the project")
    nested.rename(tmp_path / "moved away")
    gone = await checkpoints.snapshot(workspace, "without it")
    nested.mkdir()
    (nested / "new.txt").write_text("new", encoding="utf-8")
    after = await checkpoints.snapshot(workspace, "an ordinary folder")

    changed = await checkpoints.changes(workspace, gone, after)
    assert [change.path for change in changed] == ["lib/new.txt"]
