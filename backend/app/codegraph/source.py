"""Source lines for the code map's connection details.

Only files inside the workspace are read, and never through a symbolic link
or junction (a link could point anywhere on the machine, B-066/B-067). A file
that cannot be read safely simply has no line text; the line numbers remain.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from ..sandbox.jail import JailError, resolve_in_jail
from .index import MAX_FILE_BYTES

#: Characters kept of one source line.
MAX_LINE_CHARS = 240


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def safe_source_file(root: Path, relative: str) -> Path | None:
    """The workspace file ``relative`` names, or None if it is missing, too
    large, outside the workspace, or reached through a link."""

    posix = PurePosixPath(relative)
    if posix.is_absolute() or ".." in posix.parts or not posix.parts:
        return None
    try:
        resolved = resolve_in_jail(root, relative)
    except JailError:
        return None
    current = root
    for part in posix.parts:
        current = current / part
        if _is_link(current):
            return None
    try:
        if not current.is_file() or current.stat().st_size > MAX_FILE_BYTES:
            return None
    except OSError:
        return None
    return resolved


def read_lines(
    root: Path, wanted: Iterable[tuple[str, int]]
) -> dict[tuple[str, int], str]:
    """The text of each ``(path, line)`` asked for, stripped and bounded."""

    by_path: dict[str, set[int]] = {}
    for path, line in wanted:
        if line > 0:
            by_path.setdefault(path, set()).add(line)
    found: dict[tuple[str, int], str] = {}
    for path, lines in by_path.items():
        target = safe_source_file(root, path)
        if target is None:
            continue
        try:
            text = target.read_bytes().decode("utf-8", errors="replace")
        except OSError:
            continue
        rows = text.splitlines()
        for line in lines:
            if line <= len(rows):
                found[(path, line)] = rows[line - 1].strip()[:MAX_LINE_CHARS]
    return found
