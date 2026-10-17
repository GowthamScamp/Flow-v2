"""Turn checkpoints: the workspace as it was before each agent turn.

A shadow git repository per workspace lives in app data
(``<DATA_DIR>/checkpoints/<id>.git``) and uses the workspace as its work tree.
It never touches the user's own repository, index or branches, and works in
folders that are not git repositories at all. Before a turn, everything not
ignored is committed to it; rolling a turn back restores that commit —
including files the turn (or a command it ran) deleted — and removes files the
turn created. A snapshot of the state being rolled back is taken first, so a
rollback can itself be undone.

The workspace's ``.gitignore`` applies, plus a built-in list of dependency
and build folders that are never worth snapshotting.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .sandbox.jail import JailError, resolve_in_jail
from .sandbox.process import scrubbed_environment
from .tools.code.workspace_files import SKIP_DIRS

_TIMEOUT_S = 120.0
_EXCLUDES = [*(f"/{name}/" for name in sorted(SKIP_DIRS)), "*.pyc", ".DS_Store"]


class CheckpointError(RuntimeError):
    """A snapshot or rollback could not be completed; the message says why."""


@dataclass
class RollbackResult:
    restored: int
    removed: list[str] = field(default_factory=list)
    #: The state just before the rollback, so the rollback can be undone.
    undo_commit: str | None = None
    #: Paths left as they are: reached through a link that predates the turn,
    #: or a file another program holds open.
    skipped: list[str] = field(default_factory=list)


def git_available() -> bool:
    return shutil.which("git") is not None


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _leading_link(workspace: Path, relative: str) -> Path | None:
    """The first folder on the way to ``relative`` that is a link, if any.

    Git walks into a junction as though it were an ordinary folder, so a path
    the snapshot lists can lead through one. Acting on such a path acts on
    whatever the link points at.
    """

    current = workspace
    for part in PurePosixPath(relative).parts[:-1]:
        current = current / part
        if _is_link(current):
            return current
    return None


def _remove_link(path: Path) -> None:
    """Remove a link itself, never the folder or file it points at."""

    if path.is_junction() or (os.name == "nt" and path.is_dir()):
        os.rmdir(path)
    else:
        path.unlink()


class TurnCheckpoints:
    def __init__(self, data_dir: Path) -> None:
        self._root = data_dir / "checkpoints"

    def _git_dir(self, workspace: Path) -> Path:
        key = os.path.normcase(str(workspace.resolve()))
        return self._root / f"{hashlib.sha256(key.encode()).hexdigest()[:20]}.git"

    def _run(
        self,
        workspace: Path,
        *args: str,
        check: bool = True,
        stdin_text: str | None = None,
    ) -> str:
        git = shutil.which("git")
        if git is None:
            raise CheckpointError("git is not installed, so turn snapshots are off")
        git_dir = self._git_dir(workspace)
        try:
            done = subprocess.run(
                [git, f"--git-dir={git_dir}", f"--work-tree={workspace}", *args],
                cwd=workspace,
                capture_output=True,
                input=stdin_text,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=_TIMEOUT_S,
                env={
                    **scrubbed_environment(),
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_AUTHOR_NAME": "Flow",
                    "GIT_AUTHOR_EMAIL": "checkpoints@flow.invalid",
                    "GIT_COMMITTER_NAME": "Flow",
                    "GIT_COMMITTER_EMAIL": "checkpoints@flow.invalid",
                },
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CheckpointError("the snapshot took too long and was skipped") from exc
        if check and done.returncode != 0:
            raise CheckpointError((done.stderr or done.stdout).strip()[:500])
        return done.stdout

    def _ensure_repo(self, workspace: Path) -> None:
        git_dir = self._git_dir(workspace)
        if (git_dir / "HEAD").is_file():
            return
        self._root.mkdir(parents=True, exist_ok=True)
        self._run(workspace, "init", "--quiet")
        for key, value in (
            ("core.autocrlf", "false"),
            ("core.safecrlf", "false"),
            ("core.longpaths", "true"),
            ("commit.gpgsign", "false"),
            ("gc.auto", "256"),
        ):
            self._run(workspace, "config", key, value)
        (git_dir / "info").mkdir(exist_ok=True)
        (git_dir / "info" / "exclude").write_text(
            "\n".join(_EXCLUDES) + "\n", encoding="utf-8"
        )

    def _snapshot_sync(self, workspace: Path, label: str) -> str:
        self._ensure_repo(workspace)
        # A file another program holds locked is skipped, not fatal: the rest
        # of the workspace is still worth having.
        self._run(workspace, "add", "--all", "--ignore-errors", check=False)
        self._run(
            workspace, "commit", "--quiet", "--allow-empty", "--no-verify", "-m", label
        )
        return self._run(workspace, "rev-parse", "HEAD").strip()

    async def snapshot(self, workspace: str | Path, label: str) -> str:
        return await asyncio.to_thread(self._snapshot_sync, Path(workspace), label)

    def _rollback_sync(self, workspace: Path, commit: str) -> RollbackResult:
        if not all(c in "0123456789abcdef" for c in commit) or len(commit) < 7:
            raise CheckpointError("not a checkpoint id")
        self._run(workspace, "cat-file", "-e", f"{commit}^{{commit}}")
        undo = self._snapshot_sync(workspace, f"before rolling back to {commit[:12]}")
        created = [
            line
            for line in self._run(
                workspace,
                "diff",
                "--name-only",
                "--no-renames",
                "--diff-filter=A",
                commit,
                undo,
            ).splitlines()
            if line.strip()
        ]
        changed = [
            line
            for line in self._run(
                workspace, "diff", "--name-only", "--no-renames", commit, undo
            ).splitlines()
            if line.strip()
        ]
        removed: list[str] = []
        skipped: list[str] = []
        for relative in created:
            link = _leading_link(workspace, relative)
            if link is not None:
                # Reached through a link: deleting the file would delete what
                # the link points at. A link the checkpoint did not have is the
                # turn's own, so it goes -- as a link.
                key = link.relative_to(workspace).as_posix()
                if key in removed or key in skipped:
                    continue
                try:
                    if self._tracked(workspace, commit, key):
                        skipped.append(key)
                    else:
                        _remove_link(link)
                        removed.append(key)
                except OSError:
                    skipped.append(key)
                continue
            candidate = workspace / relative
            try:
                if _is_link(candidate):
                    _remove_link(candidate)
                else:
                    target = resolve_in_jail(workspace, relative)
                    if not target.is_file():
                        continue
                    target.unlink()
                removed.append(relative)
            except JailError:
                continue
            except OSError:
                # Held open by another program: leave it rather than stop
                # halfway with the rest of the workspace not yet restored.
                skipped.append(relative)
        created_paths = set(created)
        restore: list[str] = []
        for path in changed:
            if path in created_paths:
                continue
            if _leading_link(workspace, path) is not None:
                # `git checkout` would write through the link into its target.
                skipped.append(path)
            else:
                restore.append(path)
        if restore:
            # Paths on stdin: a long list would overflow a Windows command line.
            self._run(
                workspace,
                "checkout",
                commit,
                "--pathspec-from-file=-",
                "--pathspec-file-nul",
                stdin_text="\0".join(restore),
            )
        return RollbackResult(
            restored=len(restore), removed=removed, undo_commit=undo, skipped=skipped
        )

    def _tracked(self, workspace: Path, commit: str, relative: str) -> bool:
        """Whether the checkpoint has anything at this path."""

        try:
            self._run(workspace, "cat-file", "-e", f"{commit}:{relative}")
        except CheckpointError:
            return False
        return True

    async def rollback(self, workspace: str | Path, commit: str) -> RollbackResult:
        return await asyncio.to_thread(self._rollback_sync, Path(workspace), commit)
