"""Which files in a workspace the agent's search tools look at.

Two backends answer the same question. ripgrep — bundled with the packaged app,
or found on PATH — is fast and already honours ``.gitignore``. Without it the
Python walk below reads every ``.gitignore`` from the root down (with
``pathspec``, git's own wildmatch rules), skips the directories nobody wants
searched, and leaves out binary files. Both stay inside the workspace jail.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path

import pathspec

#: Never worth searching, ignored or not: VCS internals, dependency trees,
#: caches, build output, and the code graph this app writes.
SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "dist",
        "build",
        "graphify-out",
    }
)
MAX_WALK_FILES = 50_000


def ripgrep_binary() -> str | None:
    """The bundled ripgrep, an explicit override, or one on PATH."""

    override = os.environ.get("FLOW_RG")
    if override and Path(override).is_file():
        return override
    executable = "rg.exe" if os.name == "nt" else "rg"
    bundled_roots = [Path(sys.executable).resolve().parent]
    frozen_root = getattr(sys, "_MEIPASS", None)
    if isinstance(frozen_root, str):
        bundled_roots.insert(0, Path(frozen_root))
    for root in bundled_roots:
        candidate = root / "bin" / executable
        if candidate.is_file():
            return str(candidate)
    return shutil.which("rg")


def _ignore_spec(folder: Path) -> pathspec.PathSpec[pathspec.Pattern] | None:
    gitignore = folder / ".gitignore"
    try:
        if not gitignore.is_file() or gitignore.stat().st_size > 512 * 1024:
            return None
        lines = gitignore.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return None
    return pathspec.PathSpec.from_lines("gitignore", lines)


def iter_workspace_files(root: Path, workspace: Path) -> Iterator[Path]:
    """Every searchable file under ``root``, honouring nested ``.gitignore`` files.

    Links are not followed out of the workspace, and the walk stops after
    ``MAX_WALK_FILES`` files so a giant tree cannot stall a tool call.
    """

    workspace = workspace.resolve()
    # (folder, spec) pairs from the workspace root down to the current folder.
    specs: dict[Path, pathspec.PathSpec[pathspec.Pattern] | None] = {}

    def ignored(path: Path, is_dir: bool) -> bool:
        # Only the ignore files of a path's own ancestors can apply to it.
        for folder in path.parents:
            spec = specs.get(folder)
            if spec is not None:
                relative = path.relative_to(folder).as_posix()
                if spec.match_file(relative + ("/" if is_dir else "")):
                    return True
            if folder == workspace:
                break
        return False

    # Collect ignore files above the search root too (a search in src/ still
    # honours the repository's top-level .gitignore).
    folder = root if root.is_dir() else root.parent
    chain: list[Path] = []
    while True:
        chain.append(folder)
        if folder == workspace or workspace not in folder.parents:
            break
        folder = folder.parent
    for item in reversed(chain):
        specs[item] = _ignore_spec(item)

    if root.is_file():
        yield root
        return

    count = 0
    for current, dirs, files in os.walk(root, followlinks=False):
        here = Path(current)
        if here not in specs:
            specs[here] = _ignore_spec(here)
        dirs[:] = sorted(
            name
            for name in dirs
            if name not in SKIP_DIRS
            and not _is_link(here / name)
            and not ignored(here / name, True)
        )
        for name in sorted(files):
            path = here / name
            if ignored(path, False) or _links_outside(path, workspace):
                continue
            yield path
            count += 1
            if count >= MAX_WALK_FILES:
                return


def _is_link(path: Path) -> bool:
    # followlinks=False is not enough: os.walk still walks into a Windows
    # junction, because Python does not count one as a symlink.
    return path.is_symlink() or path.is_junction()


def _links_outside(path: Path, workspace: Path) -> bool:
    """Whether ``path`` is a file link whose target lies outside the workspace."""

    if not path.is_symlink():
        return False
    try:
        return not path.resolve().is_relative_to(workspace)
    except (OSError, RuntimeError):
        return True


def is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return b"\x00" in handle.read(8_192)
    except OSError:
        return True
