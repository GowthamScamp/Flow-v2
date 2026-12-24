"""Turn checkpoints: the workspace as it was before each agent turn.

A shadow git repository per workspace lives in app data
(``<DATA_DIR>/checkpoints/<id>.git``) and uses the workspace as its work tree.
It never touches the user's own repository, index or branches, and works in
folders that are not git repositories at all. Before a turn's first change,
everything not ignored is committed to it; rolling a turn back restores that commit
— including files the turn (or a command it ran) deleted — and removes files the
turn created. A snapshot of the state being rolled back is taken first, so a
rollback can itself be undone.

The workspace's ``.gitignore`` applies, plus a built-in list of dependency
and build folders that are never worth snapshotting. Files over
``MAX_SNAPSHOT_FILE_BYTES`` stay out and are reported, and only the newest
``MAX_SNAPSHOTS`` are kept. Each snapshot is a commit of its own under a ref of its
own, not a step in one long history, which is what lets the old ones be dropped.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .sandbox.jail import JailError, resolve_in_jail
from .sandbox.process import scrubbed_environment
from .tools.code.workspace_files import SKIP_DIRS

_TIMEOUT_S = 120.0
_EXCLUDES = [*(f"/{name}/" for name in sorted(SKIP_DIRS)), "*.pyc", ".DS_Store"]
#: Files go in and come back byte for byte. These win over the project's own
#: ``.gitattributes``: with its ``* text=auto``, rolling back a turn on Windows
#: gave every restored file CRLF line endings.
_ATTRIBUTES = "* -text -ident -filter -working-tree-encoding\n"
#: A database dump or a model file would make every snapshot slow and the shadow
#: repository huge, for something that is rarely what a turn changed.
MAX_SNAPSHOT_FILE_BYTES = 50 * 1024 * 1024
MAX_SNAPSHOTS = 100
_REF_PREFIX = "refs/checkpoints/"


class CheckpointError(RuntimeError):
    """A snapshot or rollback could not be completed; the message says why."""


@dataclass
class FileChange:
    path: str
    #: None for a binary file, which has no lines to count.
    added: int | None
    removed: int | None


@dataclass
class RollbackResult:
    restored: int
    removed: list[str] = field(default_factory=list)
    #: The state just before the rollback, so the rollback can be undone.
    undo_commit: str | None = None
    #: Paths left as they are: reached through a link that predates the turn,
    #: or a file another program holds open.
    skipped: list[str] = field(default_factory=list)


@dataclass
class RollbackPreview:
    """What rolling back would do, without doing it."""

    restore: list[str] = field(default_factory=list)
    remove: list[str] = field(default_factory=list)
    #: Changed after the turn ended, by the user or by a later turn. Rolling back
    #: takes these edits with it, so the user is told first.
    changed_since: list[str] = field(default_factory=list)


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
        #: What the latest snapshot left out for being too large.
        self.skipped_large: list[str] = []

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
        (git_dir / "info" / "attributes").write_text(_ATTRIBUTES, encoding="utf-8")
        (git_dir / "info" / "exclude").write_text(
            "\n".join(_EXCLUDES) + "\n", encoding="utf-8"
        )

    def _clear_stale_lock(self, workspace: Path) -> None:
        """Remove the lock a git stopped halfway left on the shadow index.

        A computer switched off, or a snapshot that ran out of time, leaves
        ``index.lock`` behind, and git then refuses that repository for good:
        no turn could be rolled back again until the file was found and deleted
        by hand. Only Flow uses this repository, one operation at a time.
        """

        lock = self._git_dir(workspace) / "index.lock"
        try:
            age = time.time() - lock.stat().st_mtime
        except OSError:
            return
        busy = CheckpointError(
            "an earlier snapshot of this folder has not finished; try again shortly"
        )
        # Windows refuses to delete a file its writer still holds. Elsewhere it
        # would not, so a writer gets as long as it is ever given.
        if os.name != "nt" and age < _TIMEOUT_S:
            raise busy
        try:
            lock.unlink(missing_ok=True)
        except OSError as exc:
            raise busy from exc

    def _too_large(self, workspace: Path) -> list[str]:
        """New or changed files over the limit, as paths relative to the workspace."""

        listed = self._run(
            workspace, "ls-files", "-z", "--others", "--modified", "--exclude-standard"
        )
        large: list[str] = []
        for relative in sorted({item for item in listed.split("\0") if item}):
            try:
                path = workspace / relative
                if (
                    not path.is_symlink()
                    and path.stat().st_size > MAX_SNAPSHOT_FILE_BYTES
                ):
                    large.append(relative)
            except OSError:
                continue
        return large

    def _nested_projects(self, workspace: Path) -> list[str]:
        """Repositories inside this one, which a snapshot leaves alone.

        It records only that one is there: what is in it was never part of a
        snapshot. But Git looked into it each time, to see whether it had
        changed, with that project's own settings, which can name programs to
        run. One whose folder has gone is dropped here, as Git no longer will.
        """

        listed = self._run(workspace, "ls-files", "--stage", "-z")
        there: list[str] = []
        gone: list[str] = []
        for entry in listed.split("\0"):
            if entry.startswith("160000 "):
                path = entry.partition("\t")[2]
                (there if os.path.lexists(workspace / path) else gone).append(path)
        if gone:
            self._run(
                workspace,
                "update-index",
                "--force-remove",
                "-z",
                "--stdin",
                stdin_text="\0".join(gone),
            )
        return there

    def _stage(self, workspace: Path) -> str:
        """The workspace as it is now, as a tree in the shadow repository."""

        self._ensure_repo(workspace)
        self._clear_stale_lock(workspace)
        self.skipped_large = self._too_large(workspace)
        left_out = [*self.skipped_large, *self._nested_projects(workspace)]
        # A file another program holds locked is skipped, not fatal: the rest
        # of the workspace is still worth having.
        if left_out:
            self._run(
                workspace,
                "add",
                "--all",
                "--ignore-errors",
                "--pathspec-from-file=-",
                "--pathspec-file-nul",
                check=False,
                stdin_text="\0".join(
                    [".", *(f":(exclude,literal){path}" for path in left_out)]
                ),
            )
        else:
            self._run(workspace, "add", "--all", "--ignore-errors", check=False)
        return self._run(workspace, "write-tree").strip()

    def _prune(self, workspace: Path) -> None:
        """Drop the oldest snapshots, a batch at a time: gc is not free."""

        refs = self._run(
            workspace,
            "for-each-ref",
            "--sort=-refname",
            "--format=%(refname)",
            _REF_PREFIX,
        ).split()
        if len(refs) <= MAX_SNAPSHOTS + MAX_SNAPSHOTS // 5:
            return
        # Snapshots from before each had a ref of its own hang off one branch.
        legacy = self._run(
            workspace, "for-each-ref", "--format=%(refname)", "refs/heads/"
        ).split()
        self._run(
            workspace,
            "update-ref",
            "--stdin",
            "-z",
            # NUL-separated: a newline in text sent to git becomes CRLF on Windows.
            stdin_text="".join(
                f"delete {ref}\0\0" for ref in (*refs[MAX_SNAPSHOTS:], *legacy)
            ),
        )
        self._run(workspace, "reflog", "expire", "--expire=now", "--all", check=False)
        self._run(workspace, "gc", "--prune=now", "--quiet", check=False)

    def _snapshot_sync(self, workspace: Path, label: str) -> str:
        tree = self._stage(workspace)
        commit = self._run(workspace, "commit-tree", tree, "-m", label).strip()
        # By time, so the newest is known even within a second, when commit dates tie.
        self._run(
            workspace,
            "update-ref",
            f"{_REF_PREFIX}{time.time_ns():020d}-{commit}",
            commit,
        )
        self._prune(workspace)
        return commit

    async def snapshot(self, workspace: str | Path, label: str) -> str:
        return await asyncio.to_thread(self._snapshot_sync, Path(workspace), label)

    def _require(self, workspace: Path, commit: str) -> None:
        if not all(c in "0123456789abcdef" for c in commit) or len(commit) < 7:
            raise CheckpointError("not a checkpoint id")
        try:
            self._run(workspace, "cat-file", "-e", f"{commit}^{{commit}}")
        except CheckpointError as exc:
            raise CheckpointError(
                "This turn's snapshot is no longer kept: only the newest "
                f"{MAX_SNAPSHOTS} are. Its files can still be reverted one at a time."
            ) from exc

    def _names(self, workspace: Path, old: str, new: str, *flags: str) -> list[str]:
        """Paths that differ. NUL-separated, or git quotes any non-ASCII name and the
        quoted form then names no file."""

        listed = self._run(
            workspace, "diff", "--name-only", "--no-renames", "-z", *flags, old, new
        )
        return [item for item in listed.split("\0") if item]

    def _changes_sync(self, workspace: Path, old: str, new: str) -> list[FileChange]:
        self._require(workspace, old)
        self._require(workspace, new)
        listed = self._run(
            workspace, "diff", "--numstat", "--no-renames", "-z", old, new
        )
        changes: list[FileChange] = []
        for item in listed.split("\0"):
            parts = item.split("\t", 2)
            if len(parts) == 3:
                added, removed, path = parts
                changes.append(
                    FileChange(
                        path,
                        int(added) if added.isdigit() else None,
                        int(removed) if removed.isdigit() else None,
                    )
                )
        return changes

    async def changes(
        self, workspace: str | Path, old: str, new: str
    ) -> list[FileChange]:
        """Each file that differs between two snapshots, with lines added and gone."""
        return await asyncio.to_thread(self._changes_sync, Path(workspace), old, new)

    def _preview_sync(
        self, workspace: Path, commit: str, after_commit: str | None
    ) -> RollbackPreview:
        self._require(workspace, commit)
        now = self._stage(workspace)
        created = self._names(workspace, commit, now, "--diff-filter=A")
        changed = self._names(workspace, commit, now)
        since: list[str] = []
        if after_commit:
            self._require(workspace, after_commit)
            since = self._names(workspace, after_commit, now)
        return RollbackPreview(
            restore=[path for path in changed if path not in set(created)],
            remove=created,
            changed_since=since,
        )

    async def preview(
        self, workspace: str | Path, commit: str, *, after_commit: str | None = None
    ) -> RollbackPreview:
        return await asyncio.to_thread(
            self._preview_sync, Path(workspace), commit, after_commit
        )

    def _rollback_sync(self, workspace: Path, commit: str) -> RollbackResult:
        self._require(workspace, commit)
        undo = self._snapshot_sync(workspace, f"before rolling back to {commit[:12]}")
        created = self._names(workspace, commit, undo, "--diff-filter=A")
        changed = self._names(workspace, commit, undo)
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
