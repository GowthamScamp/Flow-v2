"""
Path jail: resolve a model-supplied path against the workspace root and refuse
anything that escapes it. This is the first line of the sandbox story — a
hallucinated ``../../etc/passwd`` or an absolute ``/etc/shadow`` from the model
must never reach the filesystem, whether or not the Docker sandbox is active.

We resolve symlinks too — and, on Windows, junctions, which ``realpath``
follows the same way — so a link *inside* the workspace pointing *outside* it
can't be used to break out. Comparison is case-insensitive where the
filesystem is (``WindowsPath`` equality), the ``\\\\?\\`` long-path prefix is
normalised away on both sides, and Windows-only escape hatches are refused:
alternate data streams (``file.txt:hidden``) and reserved device names
(``CON``, ``NUL``, ``COM1`` …), which address devices rather than files.

Resolving is a check made *before* a write. ``ensure_still_in_jail`` repeats it
on the real path afterwards (or just before a rename), so a link swapped in
between the two cannot carry a write outside unnoticed.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

_WINDOWS = os.name == "nt"
_LONG_PREFIX = "\\\\?\\"
_RESERVED = re.compile(
    r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?$", re.IGNORECASE
)


class JailError(Exception):
    """Raised when a requested path resolves outside the workspace root."""


def _real(path: str | os.PathLike[str]) -> Path:
    resolved = os.path.realpath(path)
    if resolved.startswith(_LONG_PREFIX + "UNC\\"):
        resolved = "\\\\" + resolved[len(_LONG_PREFIX + "UNC\\") :]
    elif resolved.startswith(_LONG_PREFIX):
        resolved = resolved[len(_LONG_PREFIX) :]
    return Path(resolved)


def _inside(resolved: Path, root: Path) -> bool:
    return resolved == root or root in resolved.parents


def _check_components(requested: str, relative: str) -> None:
    if not _WINDOWS:
        return
    for part in relative.split("/"):
        if not part:
            continue
        if ":" in part:
            raise JailError(
                f'Path "{requested}" names an alternate data stream or a drive; '
                "only plain workspace paths are allowed."
            )
        if _RESERVED.match(part.rstrip(" .")):
            raise JailError(
                f'Path "{requested}" uses a reserved Windows device name and was '
                "refused."
            )


def _without_imagined_root(root: Path, path: str) -> str:
    """``workspace/util.py`` as ``util.py``, unless the project has such a folder.

    Small models assume a sandbox's root is /workspace, and then every call fails.
    This only shortens a path, which the checks that follow still apply to.
    """

    first, _, rest = path.partition("/")
    if first != "workspace" or (root / first).exists():
        return path
    return rest or "."


def resolve_in_jail(workspace_root: str | os.PathLike[str], requested: str) -> Path:
    """Return the absolute, real path for ``requested`` inside the workspace,
    or raise ``JailError`` if it would escape.

    The model only ever addresses the workspace. An absolute path that lands
    inside it is honoured -- test output and tracebacks hand the model such
    paths -- and any other drive path is refused. Any other absolute path is
    taken as relative to the workspace (its leading slash is stripped).
    """
    root = Path(workspace_root).resolve()
    resolved_root = _real(root)
    text = str(requested).replace("\\", "/")
    if "\0" in text:
        raise JailError("A path cannot hold a null character.")

    if _WINDOWS and re.match(r"^[A-Za-z]:", text):
        _check_components(requested, text[2:].lstrip("/"))
        absolute = _real(text)
        if not _inside(absolute, resolved_root):
            raise JailError(
                f'Path "{requested}" is outside the workspace and was refused; '
                "use a path inside the workspace."
            )
        return absolute
    if not _WINDOWS and text.startswith("/"):
        absolute = _real(text)
        if _inside(absolute, resolved_root):
            return absolute

    req = _without_imagined_root(root, text.lstrip("/"))
    _check_components(requested, req)
    candidate = root / req

    # Resolve without requiring existence (strict=False) so writes to new files
    # still get jailed. os.path.realpath collapses .. and follows symlinks and
    # junctions.
    resolved = _real(candidate)

    if not _inside(resolved, resolved_root):
        raise JailError(
            f'Path "{requested}" resolves outside the workspace root and was refused.'
        )
    return resolved


def ensure_still_in_jail(workspace_root: str | os.PathLike[str], path: Path) -> None:
    """Re-check a path at the moment of use (the resolve→write race).

    The real path of ``path`` — or of its folder, for a file not yet created —
    must still be inside the workspace; a link swapped in since the first check
    fails here instead of redirecting the write.
    """

    root = _real(Path(workspace_root).resolve())
    target = path if path.exists() else path.parent
    if not _inside(_real(target), root):
        raise JailError(
            f'"{path.name}" no longer resolves inside the workspace (a link changed '
            "while the edit was being made); the change was not applied."
        )
