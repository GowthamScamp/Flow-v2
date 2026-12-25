"""A rollback never deletes, or writes over, a file its snapshot did not hold.

Every file missing from the snapshot counted as made by the turn and was deleted, one
ignored by ``.gitignore``, too large or held by another program included. Those were
there before the turn; the snapshot had only left them out.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from app import checkpoints as checkpoints_module
from app.checkpoints import TurnCheckpoints, git_available

pytestmark = pytest.mark.skipif(not git_available(), reason="git is not installed")


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    workspace = tmp_path / "project"
    workspace.mkdir()
    return workspace


@pytest.fixture
def store(tmp_path: Path) -> TurnCheckpoints:
    return TurnCheckpoints(tmp_path / "data")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode())


def _old_style(
    store: TurnCheckpoints, folder: Path, label: str = "before run x"
) -> str:
    """A snapshot as Flow took them before it noted what they leave out."""

    tree = store._stage(folder)
    commit = store._run(folder, "commit-tree", tree, "-m", label).strip()
    store._keep(folder, checkpoints_module._REF_PREFIX, commit)
    return commit


def _age(*paths: Path) -> None:
    """Date these files an hour back, as files that were there before the turn."""

    then = time.time() - 3_600
    for path in paths:
        os.utime(path, (then, then))


@pytest.mark.asyncio
async def test_an_ignored_file_survives_a_turn_that_rewrote_gitignore(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / ".gitignore", ".env\nlocal/\n")
    _write(folder / ".env", "KEY=1\n")
    _write(folder / "local" / "deep" / "db.sqlite", "rows")
    commit = await store.snapshot(folder, "before")
    _write(folder / ".gitignore", "")
    _write(folder / "made.txt", "by the turn")

    preview = await store.preview(folder, commit)
    result = await store.rollback(folder, commit)

    assert preview.remove == ["made.txt"]
    assert preview.left_out == [".env", "local/deep/db.sqlite"]
    assert (folder / ".env").read_bytes() == b"KEY=1\n"
    assert (folder / "local" / "deep" / "db.sqlite").exists()
    assert (folder / ".gitignore").read_bytes() == b".env\nlocal/\n"
    assert not (folder / "made.txt").exists()
    assert result.removed == ["made.txt"]
    assert result.left_out == [".env", "local/deep/db.sqlite"]


@pytest.mark.asyncio
async def test_what_the_turn_made_beside_an_ignored_file_is_still_removed(
    store: TurnCheckpoints, folder: Path
) -> None:
    # A folder holding nothing but an ignored file is not itself ignored.
    _write(folder / ".gitignore", "*.env\n")
    _write(folder / "config" / "local.env", "KEY=1\n")
    (folder / "empty").mkdir()
    commit = await store.snapshot(folder, "before")
    _write(folder / "config" / "settings.py", "x = 1\n")
    _write(folder / "empty" / "new.py", "x = 1\n")

    result = await store.rollback(folder, commit)

    assert sorted(result.removed) == ["config/settings.py", "empty/new.py"]
    assert result.left_out == []
    assert (folder / "config" / "local.env").exists()


@pytest.mark.asyncio
async def test_a_large_file_that_shrank_is_kept_as_it_is(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    _write(folder / "grown.csv", "an early version")
    _write(folder / "a.txt", "before")
    await store.snapshot(folder, "an earlier turn")
    _write(folder / "dump.sql", "x" * 2_000)
    _write(folder / "grown.csv", "y" * 2_000)
    commit = await store.snapshot(folder, "before")
    _write(folder / "dump.sql", "smaller now")
    _write(folder / "grown.csv", "smaller too")
    _write(folder / "a.txt", "after")

    result = await store.rollback(folder, commit)

    assert (folder / "dump.sql").read_bytes() == b"smaller now"
    # The snapshot holds this one only as it was a turn earlier.
    assert (folder / "grown.csv").read_bytes() == b"smaller too"
    assert (folder / "a.txt").read_bytes() == b"before"
    assert result.left_out == ["dump.sql", "grown.csv"]
    assert result.restored == 1


@pytest.mark.asyncio
async def test_a_file_that_could_not_be_added_is_kept(
    store: TurnCheckpoints, folder: Path
) -> None:
    # Git refuses to add a repository with no commit, as it does a locked file.
    _write(folder / "a.txt", "before")
    _write(folder / "lib" / "mine.py", "x = 1\n")
    await asyncio.to_thread(
        subprocess.run, ["git", "init", "-q"], cwd=folder / "lib", check=True
    )
    commit = await store.snapshot(folder, "before")
    (folder / "lib" / ".git").rename(folder.parent / "moved-git")

    result = await store.rollback(folder, commit)

    assert (folder / "lib" / "mine.py").exists()
    assert result.left_out == ["lib/mine.py"]


@pytest.mark.asyncio
async def test_an_older_snapshot_keeps_what_it_may_have_left_out(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / ".gitignore", "*.env\n")
    _write(folder / "app" / ".gitignore", "/local.db\n")
    _write(folder / "a.env", "KEY=1\n")
    _write(folder / "app" / "local.db", "rows")
    commit = _old_style(store, folder)
    _write(folder / ".gitignore", "")
    _write(folder / "app" / ".gitignore", "")
    # Written again since, so only the snapshot's own rules tell.
    _write(folder / "a.env", "KEY=2\n")
    _write(folder / "app" / "local.db", "more rows")
    _write(folder / "was-locked.txt", "older than the snapshot")
    _age(folder / "was-locked.txt")
    _write(folder / "made.txt", "by the turn")

    preview = await store.preview(folder, commit)
    result = await store.rollback(folder, commit)

    assert preview.remove == result.removed == ["made.txt"]
    assert result.left_out == ["a.env", "app/local.db", "was-locked.txt"]
    assert (folder / "a.env").read_bytes() == b"KEY=2\n"


@pytest.mark.asyncio
async def test_undoing_a_rollback_from_before_the_note_is_exact(
    store: TurnCheckpoints, folder: Path
) -> None:
    # The rollback put old.txt back; Windows dates such a file as it was before, so
    # it was taken for one the snapshot had left out.
    _write(folder / "old.txt", "deleted by the turn")
    commit = await store.snapshot(folder, "before")
    (folder / "old.txt").unlink()
    _write(folder / "new.txt", "made by the turn")
    undo = _old_style(store, folder, f"before rolling back to {commit[:12]}")
    (folder / "new.txt").unlink()
    _write(folder / "old.txt", "deleted by the turn")
    _age(folder / "old.txt")
    _write(folder / "mine.txt", "older than all of it")
    _age(folder / "mine.txt")

    result = await store.rollback(folder, undo)

    assert not (folder / "old.txt").exists()
    assert (folder / "new.txt").read_bytes() == b"made by the turn"
    assert result.left_out == ["mine.txt"]


@pytest.mark.asyncio
async def test_many_ignore_files_are_read_at_once(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # One git for each of them: fifteen seconds for a preview in a large project.
    for number in range(40):
        _write(folder / f"p{number}" / ".gitignore", f"/{number}.env\n")
        _write(folder / f"p{number}" / f"{number}.env", "KEY=1\n")
    commit = _old_style(store, folder)
    for number in range(40):
        _write(folder / f"p{number}" / ".gitignore", "")
    started = 0
    run = subprocess.run

    def counted(*args: Any, **kwargs: Any) -> Any:
        nonlocal started
        started += 1
        return run(*args, **kwargs)

    monkeypatch.setattr(checkpoints_module.subprocess, "run", counted)
    preview = await store.preview(folder, commit)

    assert len(preview.left_out) == 40 and preview.remove == []
    assert started < 25


@pytest.mark.asyncio
async def test_a_list_too_long_to_note_is_worked_out_instead(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "_MAX_NOTE_CHARS", 40)
    _write(folder / ".gitignore", "*.env\n")
    for number in range(9):
        _write(folder / f"{number}.env", "KEY=1\n")
    commit = await store.snapshot(folder, "before")
    _write(folder / ".gitignore", "")
    _write(folder / "made.txt", "by the turn")

    result = await store.rollback(folder, commit)

    assert result.removed == ["made.txt"]
    assert len(result.left_out) == 9


@pytest.mark.asyncio
async def test_undoing_a_rollback_keeps_what_its_own_snapshot_left_out(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / ".gitignore", ".env\n")
    _write(folder / ".env", "KEY=1\n")
    _write(folder / "a.txt", "after")

    # Takes the turn's .gitignore away, so .env is no longer an ignored file.
    done = await store.rollback(folder, commit)
    assert done.undo_commit is not None
    undone = await store.rollback(folder, done.undo_commit)

    assert (folder / ".env").read_bytes() == b"KEY=1\n"
    assert undone.left_out == [".env"]
    assert (folder / "a.txt").read_bytes() == b"after"
    assert (folder / ".gitignore").read_bytes() == b".env\n"


@pytest.mark.asyncio
async def test_a_file_kept_is_not_called_lost(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / ".gitignore", ".env\n")
    _write(folder / ".env", "KEY=1\n")
    before = await store.snapshot(folder, "before")
    _write(folder / ".gitignore", "")
    after = await store.snapshot(folder, "after")
    _write(folder / ".env", "KEY=2\n")
    _write(folder / "mine.txt", "my own")

    preview = await store.preview(folder, before, after_commit=after)

    assert preview.changed_since == ["mine.txt"]
    assert preview.left_out == [".env"]
