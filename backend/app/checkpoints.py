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
from pathlib import Path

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


def git_available() -> bool:
    return shutil.which("git") is not None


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
                    "GIT_AUTHOR_NAME": "open Friday",
                    "GIT_AUTHOR_EMAIL": "checkpoints@open-friday.invalid",
                    "GIT_COMMITTER_NAME": "open Friday",
                    "GIT_COMMITTER_EMAIL": "checkpoints@open-friday.invalid",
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
        for relative in created:
            try:
                target = resolve_in_jail(workspace, relative)
            except JailError:
                continue
            if target.is_file() or target.is_symlink():
                target.unlink()
                removed.append(relative)
        restore = [path for path in changed if path not in set(created)]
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
        return RollbackResult(restored=len(restore), removed=removed, undo_commit=undo)

    async def rollback(self, workspace: str | Path, commit: str) -> RollbackResult:
        return await asyncio.to_thread(self._rollback_sync, Path(workspace), commit)
