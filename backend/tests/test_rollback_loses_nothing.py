"""A rollback, and undoing it, lose nothing that is in the folder.

What the snapshot taken first cannot hold was deleted or written over all the same, one
file held open by another program ended a rollback halfway with no way back, and a name
that differs only in its capitals was deleted by undoing.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from app import checkpoints as checkpoints_module
from app.checkpoints import CheckpointError, TurnCheckpoints, git_available

pytestmark = pytest.mark.skipif(not git_available(), reason="git is not installed")

on_windows = pytest.mark.skipif(os.name != "nt", reason="Windows holds an open file")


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


def _files(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and ".git" not in path.relative_to(folder).parts
    }


@contextlib.contextmanager
def _held(path: Path) -> Iterator[None]:
    """Open as a running program holds its files: others may read and no more."""

    if sys.platform != "win32":
        raise AssertionError("only Windows holds a file")
    import _winapi

    handle = _winapi.CreateFile(
        str(path), _winapi.GENERIC_READ, 1, 0, _winapi.OPEN_EXISTING, 0, 0
    )
    try:
        yield
    finally:
        _winapi.CloseHandle(handle)


# ---- 1. nothing goes that is saved nowhere ----------------------------------------


@pytest.mark.asyncio
async def test_a_file_that_grew_too_large_to_save_is_left_alone(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    _write(folder / "data.csv", "before")
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / "data.csv", "by the turn")
    _write(folder / "app.db", "by the turn")
    _write(folder / "a.txt", "by the turn")
    after = await store.snapshot(folder, "after")
    _write(folder / "data.csv", "my rows" * 1_000)
    _write(folder / "app.db", "my tables" * 1_000)
    now = _files(folder)

    preview = await store.preview(folder, commit, after_commit=after)
    result = await store.rollback(folder, commit)

    assert preview.unsaved == preview.left_out == ["app.db", "data.csv"]
    assert (preview.restore, preview.remove) == (["a.txt"], [])
    assert result.unsaved == result.left_out == ["app.db", "data.csv"]
    assert _files(folder) == {**now, "a.txt": b"before"}
    assert result.undo_commit is not None
    await store.rollback(folder, result.undo_commit)
    assert _files(folder) == now


@pytest.mark.asyncio
@pytest.mark.parametrize("rule", ["*.log\n", "logs/\n"])
async def test_a_file_that_is_ignored_by_now_is_not_written_over(
    store: TurnCheckpoints, folder: Path, rule: str
) -> None:
    _write(folder / "logs" / "a.log", "before")
    commit = await store.snapshot(folder, "before")
    (folder / "logs" / "a.log").unlink()
    await store.snapshot(folder, "after")
    _write(folder / ".gitignore", rule)
    _write(folder / "logs" / "a.log", "my own")

    result = await store.rollback(folder, commit)

    assert (folder / "logs" / "a.log").read_bytes() == b"my own"
    assert result.unsaved == ["logs/a.log"]


@pytest.mark.asyncio
async def test_a_deleted_file_comes_back_into_a_folder_that_is_ignored_by_now(
    store: TurnCheckpoints, folder: Path
) -> None:
    # Nothing is there to lose, whatever .gitignore says of its folder.
    _write(folder / "logs" / "a.log", "before")
    commit = await store.snapshot(folder, "before")
    (folder / "logs" / "a.log").unlink()
    await store.snapshot(folder, "after")
    _write(folder / ".gitignore", "logs/\n")
    _write(folder / "logs" / "b.log", "my own")

    result = await store.rollback(folder, commit)

    assert _files(folder) == {"logs/a.log": b"before", "logs/b.log": b"my own"}
    assert result.left_out == []


@pytest.mark.asyncio
@pytest.mark.parametrize("anew", [False, True])
async def test_the_files_of_a_project_made_since_are_not_lost(
    store: TurnCheckpoints, folder: Path, anew: bool
) -> None:
    # A snapshot goes on holding a folder it knew. Of one made anew it holds only
    # that a project is there, and not what is in it.
    _write(folder / "lib" / "mine.py", "before")
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / "a.txt", "by the turn")
    if anew:
        (folder / "lib" / "mine.py").unlink()
        await store.snapshot(folder, "after")
    _write(folder / "lib" / "mine.py", "my own")
    who = ("-c", "user.name=n", "-c", "user.email=n@example.com")
    for args in (("init", "-q"), ("add", "-A"), (*who, "commit", "-qm", "x")):
        await asyncio.to_thread(
            subprocess.run, ["git", *args], cwd=folder / "lib", check=True
        )
    now = _files(folder)

    result = await store.rollback(folder, commit)

    assert (folder / "a.txt").read_bytes() == b"before"
    if anew:
        assert (folder / "lib" / "mine.py").read_bytes() == b"my own"
        assert "lib/mine.py" in result.unsaved
    assert result.undo_commit is not None
    await store.rollback(folder, result.undo_commit)
    assert _files(folder) == now


@pytest.mark.asyncio
async def test_a_file_that_became_a_folder_with_something_to_lose_in_it(
    store: TurnCheckpoints, folder: Path
) -> None:
    # To put the file back, git deleted the folder with all that was in it.
    _write(folder / ".gitignore", ".env\n*.db\n")
    _write(folder / "server", "a script")
    _write(folder / "tool", "another")
    commit = await store.snapshot(folder, "before")
    for name in ("server", "tool"):
        (folder / name).unlink()
        _write(folder / name / "main.py", "by the turn")
    await store.snapshot(folder, "after")
    _write(folder / "server" / ".env", "MY KEY")
    _write(folder / "server" / "users.db", "MY ROWS")
    now = _files(folder)

    preview = await store.preview(folder, commit)
    result = await store.rollback(folder, commit)

    assert preview.unsaved == result.unsaved == ["server"]
    assert result.skipped == []
    assert _files(folder) == {
        ".gitignore": b".env\n*.db\n",
        "server/.env": b"MY KEY",
        "server/users.db": b"MY ROWS",
        "tool": b"another",
    }
    assert result.undo_commit is not None
    await store.rollback(folder, result.undo_commit)
    assert _files(folder) == now


@pytest.mark.asyncio
async def test_a_folder_that_became_a_file_too_large_to_save(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    _write(folder / "data" / "one.csv", "before")
    commit = await store.snapshot(folder, "before")
    (folder / "data" / "one.csv").unlink()
    (folder / "data").rmdir()
    _write(folder / "data", "my rows" * 1_000)

    result = await store.rollback(folder, commit)

    assert (folder / "data").read_bytes() == b"my rows" * 1_000
    assert result.unsaved == ["data", "data/one.csv"]


@pytest.mark.asyncio
async def test_a_file_left_alone_is_named_though_git_sees_no_difference(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    _write(folder / "always.bin", "x" * 2_000)
    _write(folder / "grown.csv", "before")
    commit = await store.snapshot(folder, "before")
    # The turn did not touch the first two; what it made is too large to save.
    _write(folder / "grown.csv", "my rows" * 1_000)
    _write(folder / "made.bin", "y" * 2_000)
    now = _files(folder)

    result = await store.rollback(folder, commit)

    assert _files(folder) == now
    # One that was too large all along is not worth a word each time.
    assert result.left_out == result.unsaved == ["grown.csv", "made.bin"]


@pytest.mark.asyncio
async def test_a_name_that_reads_as_a_pattern_brings_back_that_file_alone(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOT_FILE_BYTES", 1_000)
    _write(folder / "[ab].txt", "before")
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / "[ab].txt", "by the turn")
    _write(folder / "a.txt", "my own" * 1_000)

    await store.rollback(folder, commit)

    assert (folder / "[ab].txt").read_bytes() == b"before"
    assert (folder / "a.txt").read_bytes() == b"my own" * 1_000


@on_windows
@pytest.mark.asyncio
async def test_a_junction_where_a_file_was_is_not_emptied(
    store: TurnCheckpoints, folder: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside"
    _write(outside / "keep.txt", "precious")
    _write(folder / "data", "a file")
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    (folder / "data").unlink()
    _write(folder / "a.txt", "by the turn")
    await asyncio.to_thread(
        subprocess.run,
        ["cmd", "/c", "mklink", "/J", str(folder / "data"), str(outside)],
        check=True,
        capture_output=True,
    )

    result = await store.rollback(folder, commit)

    assert (outside / "keep.txt").read_bytes() == b"precious"
    assert (folder / "a.txt").read_bytes() == b"before"
    assert "data" in result.skipped


# ---- 2. one file in the way does not stop the rest -------------------------------


@on_windows
@pytest.mark.asyncio
async def test_a_file_held_open_is_named_and_the_rest_is_done(
    store: TurnCheckpoints, folder: Path
) -> None:
    for number in range(6):
        _write(folder / f"f{number}.txt", "before")
    commit = await store.snapshot(folder, "before")
    for number in range(6):
        _write(folder / f"f{number}.txt", "by the turn")
    _write(folder / "made.txt", "by the turn")
    _write(folder / "open.txt", "by the turn")
    now = _files(folder)

    with _held(folder / "f2.txt"), _held(folder / "open.txt"):
        result = await store.rollback(folder, commit)

    assert result.restored == 5
    assert result.removed == ["made.txt"]
    assert sorted(result.skipped) == sorted(result.held) == ["f2.txt", "open.txt"]
    kept = {f"f{number}.txt": b"before" for number in range(6)}
    assert _files(folder) == {
        **kept,
        "f2.txt": b"by the turn",
        "open.txt": b"by the turn",
    }
    assert result.undo_commit is not None
    await store.rollback(folder, result.undo_commit)
    assert _files(folder) == now


@on_windows
@pytest.mark.asyncio
async def test_a_database_a_running_program_has_open(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / "app.py", "before")
    with contextlib.closing(sqlite3.connect(folder / "dev.db")) as database:
        database.execute("create table t (x)")
        database.commit()
        commit = await store.snapshot(folder, "before")
        _write(folder / "app.py", "by the turn")
        database.execute("insert into t values (1)")
        database.commit()

        result = await store.rollback(folder, commit)

        assert result.held == ["dev.db"]
        assert database.execute("select x from t").fetchall() == [(1,)]
    assert (folder / "app.py").read_bytes() == b"before"


@pytest.mark.asyncio
async def test_when_git_stops_at_a_file_the_others_are_tried_without_it(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for number in range(9):
        _write(folder / f"f{number}.txt", "before")
    commit = await store.snapshot(folder, "before")
    for number in range(9):
        _write(folder / f"f{number}.txt", "by the turn")
    run = TurnCheckpoints._run

    def stops_at_f4(
        self: TurnCheckpoints, workspace: Path, *args: str, **kwargs: object
    ) -> str:
        if args[0] == "checkout" and "f4.txt" in str(kwargs.get("stdin_text")):
            raise CheckpointError("fatal: cannot create directory")
        return run(self, workspace, *args, **kwargs)

    monkeypatch.setattr(TurnCheckpoints, "_run", stops_at_f4)
    result = await store.rollback(folder, commit)

    assert result.held == ["f4.txt"]
    assert result.restored == 8
    assert result.undo_commit is not None


@pytest.mark.asyncio
async def test_line_endings_and_filters_do_not_count_as_a_file_not_put_back(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(folder / ".gitattributes", "* text=auto eol=crlf\n*.dat filter=lfs\n")
    names = ("lf.txt", "crlf.txt", "big.dat", "held.txt")
    texts = {"crlf.txt": "one\r\ntwo\r\n"}
    for name in names:
        _write(folder / name, texts.get(name, "one\ntwo\n"))
    now = _files(folder)
    commit = await store.snapshot(folder, "before")
    for name in names:
        _write(folder / name, "by the turn\r\nand\n")
    put_back = store._put_back

    def one_fails(
        workspace: Path, commit: str, paths: list[str], deadline: float
    ) -> list[str]:
        """As if git had stopped: the rest is judged by what differs."""

        done = [path for path in paths if path != "held.txt"]
        assert put_back(workspace, commit, done, deadline) == []
        return store._still_differ(workspace, commit, paths)

    monkeypatch.setattr(store, "_put_back", one_fails)
    result = await store.rollback(folder, commit)

    assert result.skipped == ["held.txt"]
    assert _files(folder) == {**now, "held.txt": b"by the turn\r\nand\n"}


@pytest.mark.asyncio
async def test_a_folder_read_again_meanwhile_is_not_touched(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / "a.txt", "by the turn")
    undo = await store.save_for_undo(folder, commit)
    _write(folder / "a.txt", "my own")
    # Changed since the way back was saved: left alone, for that has not got it.
    assert (await store.rollback(folder, commit, undo=undo)).unsaved == ["a.txt"]
    assert (folder / "a.txt").read_bytes() == b"my own"

    await store.snapshot(folder, "another program's")
    with pytest.raises(CheckpointError, match="nothing was changed"):
        await store.rollback(folder, commit, undo=undo)
    assert (folder / "a.txt").read_bytes() == b"my own"


# ---- 3. names that differ only in their capitals ----------------------------------


@pytest.mark.asyncio
async def test_a_name_in_other_capitals_survives_a_rollback_and_its_undo(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / "src" / "button.tsx", "the old button")
    _write(folder / "src" / "app.tsx", "app")
    commit = await store.snapshot(folder, "before")
    was = _files(folder)
    (folder / "src" / "button.tsx").unlink()
    await store.snapshot(folder, "after")
    _write(folder / "src" / "Button.tsx", "the new button")
    now = _files(folder)

    for _ in range(2):
        done = await store.rollback(folder, commit)
        assert _files(folder) == was
        assert done.undo_commit is not None
        await store.rollback(folder, done.undo_commit)
        assert _files(folder) == now


@pytest.mark.asyncio
async def test_the_projects_own_index_is_not_touched(
    store: TurnCheckpoints, folder: Path
) -> None:
    # Taking a file out of "the index" means Flow's own, in its data folder.
    async def git(*args: str) -> str:
        done = await asyncio.to_thread(
            subprocess.run,
            ["git", "-c", "user.name=n", "-c", "user.email=n@example.com", *args],
            cwd=folder,
            check=True,
            capture_output=True,
            text=True,
        )
        return done.stdout

    _write(folder / "a.txt", "committed")
    await git("init", "-q")
    await git("add", "-A")
    await git("commit", "-qm", "x")
    commit = await store.snapshot(folder, "before")
    _write(folder / "a.txt", "by the turn")
    _write(folder / "made.txt", "by the turn")
    await git("add", "made.txt")
    index = (folder / ".git" / "index").read_bytes()

    result = await store.rollback(folder, commit)

    assert result.removed == ["made.txt"]
    assert (folder / ".git" / "index").read_bytes() == index
    assert (await git("diff", "--cached", "--name-only")).split() == ["made.txt"]


# ---- the way back is kept ----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_turns_since_do_not_push_out_the_way_back(
    store: TurnCheckpoints, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(checkpoints_module, "MAX_SNAPSHOTS", 5)
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    for number in range(4):
        _write(folder / "a.txt", f"by the turn {number}")
        await store.snapshot(folder, "a turn since")
    done = await store.rollback(folder, commit)
    for number in range(12):
        _write(folder / "b.txt", str(number))
        await store.snapshot(folder, "a turn since")

    assert done.undo_commit is not None
    preview = await store.preview(folder, done.undo_commit, after_commit=commit)
    await store.rollback(folder, done.undo_commit)

    assert not preview.since_unknown
    assert preview.changed_since == ["b.txt"]
    assert (folder / "a.txt").read_bytes() == b"by the turn 3"


@pytest.mark.asyncio
async def test_a_preview_without_the_older_snapshot_says_what_it_cannot_tell(
    store: TurnCheckpoints, folder: Path
) -> None:
    _write(folder / "a.txt", "before")
    commit = await store.snapshot(folder, "before")
    _write(folder / "a.txt", "after")

    preview = await store.preview(folder, commit, after_commit="0" * 40)

    assert preview.restore == ["a.txt"]
    assert preview.since_unknown and preview.changed_since == []
