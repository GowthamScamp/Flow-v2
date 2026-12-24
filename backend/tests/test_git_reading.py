"""Looking at a folder someone else made must not run what its Git settings name.

A clone never brings settings along, but a zip or a shared folder with a ``.git`` in
it does, and Flow shows a folder's Git state as soon as the folder is opened.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from app.api_v1 import _bounded_git_status
from app.codegraph.index import WorkspaceIndex
from app.sandbox.git_reading import reading_environment
from app.sandbox.process import scrubbed_environment
from app.tools.base import ApprovalMode, ToolContext
from app.tools.code.git_tool import GitTool

Git = Callable[..., str]


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The user's own Git settings, empty and away from the real ones."""

    settings = tmp_path / "global.gitconfig"
    settings.write_text("[user]\n\tname = t\n\temail = t@example.com\n", "utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    return settings


def _git(folder: Path) -> Git:
    def run(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=folder, check=True, capture_output=True, text=True
        ).stdout

    return run


def _program(folder: Path, name: str, *, reads: bool = True) -> tuple[Path, Path]:
    """A program that leaves a file behind when it runs, and that file.

    ``reads``: it passes on what it is given, as a filter must. A connection
    program that did would wait for Git, and Git for it.
    """

    ran = folder / f"{name}.ran"
    script = folder / f"{name}.sh"
    script.write_text(
        f"#!/bin/sh\necho x >> '{ran.as_posix()}'\n{'cat' if reads else 'exit 0'}\n",
        "utf-8",
        newline="\n",
    )
    script.chmod(0o755)
    return script, ran


def _signed_commit(folder: Path, git: Git) -> str:
    """A commit that says it is signed: all it takes for the checker to be asked."""

    tree = git("rev-parse", "HEAD^{tree}").strip()
    raw = (
        f"tree {tree}\nauthor t <t@example.com> 1700000000 +0000\n"
        "committer t <t@example.com> 1700000000 +0000\n"
        "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQ\n"
        " -----END PGP SIGNATURE-----\n\nsigned\n"
    )
    return (
        subprocess.run(
            ["git", "hash-object", "-t", "commit", "-w", "--stdin"],
            cwd=folder,
            input=raw.encode(),
            capture_output=True,
            check=True,
        )
        .stdout.decode()
        .strip()
    )


@pytest.fixture
def shared_folder(tmp_path: Path, home: Path) -> tuple[Path, Git]:
    folder = tmp_path / "shared"
    folder.mkdir()
    git = _git(folder)
    git("init", "-q")
    (folder / "a.txt").write_text("one\n", "utf-8", newline="\n")
    git("add", "a.txt")
    git("commit", "-qm", "first")
    # Changed, but as long as before: Git has to read it, through the filter.
    (folder / "a.txt").write_text("two\n", "utf-8", newline="\n")
    return folder, git


@pytest.mark.parametrize("filter_name", ["x", "a=b"])
async def test_a_folders_own_filter_does_not_run(
    shared_folder: tuple[Path, Git], tmp_path: Path, filter_name: str
) -> None:
    folder, git = shared_folder
    script, ran = _program(tmp_path, "filter")
    (folder / ".gitattributes").write_text(f"* filter={filter_name}\n", "utf-8")
    git("config", f"filter.{filter_name}.clean", f"sh '{script.as_posix()}'")
    git("status", "--porcelain")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    shown = _bounded_git_status(folder)
    assert shown["available"] and any("a.txt" in line for line in shown["status"])
    ctx = ToolContext(workspace_dir=str(folder), approval_mode=ApprovalMode.READ_ONLY)
    for action in ("status", "diff", "log", "show", "branch"):
        result = await GitTool().execute({"action": action}, ctx)
        assert result.ok, (action, result.error)

    assert not ran.exists()


async def test_a_folders_own_signature_checker_does_not_run(
    shared_folder: tuple[Path, Git], tmp_path: Path
) -> None:
    folder, git = shared_folder
    script, ran = _program(tmp_path, "gpg")
    if os.name == "nt":  # Git starts this one itself, without a shell.
        script = tmp_path / "gpg.cmd"
        script.write_text(f'@echo x>>"{ran}"\r\n', "utf-8", newline="")
    git("update-ref", "HEAD", _signed_commit(folder, git))
    git("config", "gpg.program", script.as_posix())
    git("config", "log.showSignature", "true")
    git("config", "format.pretty", "%H %G?")
    git("log", "-n", "1")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    ctx = ToolContext(workspace_dir=str(folder), approval_mode=ApprovalMode.READ_ONLY)
    for action in ("log", "show"):
        result = await GitTool().execute({"action": action}, ctx)
        assert result.ok, (action, result.error)

    assert not ran.exists()


def test_the_users_own_filters_and_lfs_still_apply(
    shared_folder: tuple[Path, Git], home: Path
) -> None:
    folder, git = shared_folder
    git("config", "--global", "filter.mine.clean", "my-own-tool")
    git("config", "filter.lfs.clean", "git-lfs clean -- %f")
    git("config", "filter.theirs.process", "their-tool")

    env = reading_environment("git", folder, scrubbed_environment())

    def effective(key: str) -> str:
        done = subprocess.run(
            ["git", "config", "--get", key],
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return done.stdout.strip()

    assert effective("filter.mine.clean") == "my-own-tool"
    assert effective("filter.lfs.clean") == "git-lfs clean -- %f"
    assert effective("filter.theirs.process") == ""
    assert effective("core.fsmonitor") == "false"


def _from_a_server(folder: Path, git: Git, script: Path, missing: str) -> None:
    """Make the folder a partial clone that lacks a file, reached by ``script``."""

    git("config", "core.repositoryformatversion", "1")
    git("config", "extensions.partialClone", "origin")
    git("config", "remote.origin.url", "ssh://x@localhost/none")
    git("config", "remote.origin.promisor", "true")
    git("config", "core.sshCommand", f"sh '{script.as_posix()}'")
    name = git("rev-parse", missing).strip()
    stored = folder / ".git" / "objects" / name[:2] / name[2:]
    stored.chmod(0o600)
    stored.unlink()


async def test_something_missing_is_not_fetched_with_the_folders_program(
    shared_folder: tuple[Path, Git], tmp_path: Path
) -> None:
    folder, git = shared_folder
    script, ran = _program(tmp_path, "ssh", reads=False)
    _from_a_server(folder, git, script, "HEAD:a.txt")
    with pytest.raises(subprocess.CalledProcessError):
        git("show")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    _bounded_git_status(folder)
    ctx = ToolContext(workspace_dir=str(folder), approval_mode=ApprovalMode.READ_ONLY)
    for action in ("status", "diff", "log", "show", "branch"):
        await GitTool().execute({"action": action}, ctx)

    assert not ran.exists()


def test_the_code_graph_fetches_nothing_and_still_counts_commits(
    shared_folder: tuple[Path, Git], tmp_path: Path
) -> None:
    folder, git = shared_folder
    (folder / "a.txt").unlink()
    (folder / "b.txt").write_text("one\nmore\n", "utf-8", newline="\n")
    git("add", "-A")
    git("commit", "-qm", "renamed, and a little different")
    script, ran = _program(tmp_path, "ssh", reads=False)
    _from_a_server(folder, git, script, "HEAD:b.txt")
    with pytest.raises(subprocess.CalledProcessError):
        git("log", "--name-only", "--format=")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    index = WorkspaceIndex(folder, tmp_path / "graph")
    index.build()

    assert not ran.exists()
    assert index.churn["b.txt"] == 1


async def test_a_folders_own_hook_does_not_run(
    shared_folder: tuple[Path, Git], tmp_path: Path
) -> None:
    folder, git = shared_folder
    (folder / "a.txt").write_text("one\n", "utf-8", newline="\n")
    script, ran = _program(tmp_path, "hook", reads=False)
    hook = folder / ".git" / "hooks" / "post-index-change"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(script.read_text("utf-8"), "utf-8", newline="\n")
    hook.chmod(0o755)
    # The same text with another time on it: Git reads it, then notes the new time.
    os.utime(folder / "a.txt", (1, 1))
    git("diff")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    ctx = ToolContext(workspace_dir=str(folder), approval_mode=ApprovalMode.READ_ONLY)
    for action in ("status", "diff", "log", "show", "branch"):
        os.utime(folder / "a.txt", (5, 5))
        await GitTool().execute({"action": action}, ctx)
        _bounded_git_status(folder)

    assert not ran.exists()


async def test_a_submodules_own_diff_program_does_not_run(
    shared_folder: tuple[Path, Git], tmp_path: Path
) -> None:
    folder, git = shared_folder
    inner = folder / "sub"
    inner.mkdir()
    inside = _git(inner)
    inside("init", "-q")
    (inner / "s.txt").write_text("1\n", "utf-8", newline="\n")
    inside("add", ".")
    inside("commit", "-qm", "one")
    git("add", "sub")
    git("commit", "-qm", "with a submodule")
    (inner / "s.txt").write_text("2\n", "utf-8", newline="\n")
    inside("commit", "-qam", "two")
    script, ran = _program(tmp_path, "ext", reads=False)
    inside("config", "diff.external", f"sh '{script.as_posix()}'")
    git("config", "diff.submodule", "diff")
    git("diff")
    assert ran.exists(), "the trap itself does not work here"
    ran.unlink()

    ctx = ToolContext(workspace_dir=str(folder), approval_mode=ApprovalMode.READ_ONLY)
    shown = await GitTool().execute({"action": "diff"}, ctx)
    git("add", "sub")
    git("commit", "-qm", "moved on")
    await GitTool().execute({"action": "show"}, ctx)

    assert not ran.exists()
    # That it moved on is still said.
    assert "Subproject commit" in (shown.output or "")
