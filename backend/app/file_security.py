"""Best-effort private permissions for local runtime state, and removing a folder
whatever its entries' read-only flags.

Windows protects the per-user application data directory with its ACL. On
POSIX systems, explicitly narrow newly used directories/files so a permissive
umask cannot expose conversations, audit data, or credential references.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import stat
from collections.abc import Callable
from pathlib import Path


def ensure_private_directory(path: str | Path) -> Path:
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        with contextlib.suppress(OSError):
            target.chmod(0o700)
    return target


def ensure_private_file(path: str | Path) -> Path:
    target = Path(path)
    if os.name == "posix" and target.exists():
        with contextlib.suppress(OSError):
            target.chmod(0o600)
    return target


def _clear_read_only(
    function: Callable[..., object], path: str, error: BaseException
) -> None:
    """``shutil.rmtree``'s handler for an entry it could not remove.

    Windows will not remove a read-only file or folder, and git writes its objects
    read-only, so a folder holding a clone stopped being deleted partway (B-209).
    Such an entry has its read-only attribute cleared and is removed again. A link
    is never touched: clearing its attribute would change what it points at. Any
    other failure, such as a file held open or no rights, stands.
    """

    if (
        os.name != "nt"
        or not isinstance(error, PermissionError)
        or function not in (os.unlink, os.rmdir)
    ):
        raise error
    try:
        attributes = int(getattr(os.lstat(path), "st_file_attributes", 0))
    except OSError:
        raise error from None
    if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or not (
        attributes & stat.FILE_ATTRIBUTE_READONLY
    ):
        raise error
    os.chmod(path, stat.S_IWRITE)
    function(path)


def remove_tree(path: str | Path) -> None:
    """Remove a folder and everything in it, read-only entries included.

    As with ``shutil.rmtree``, a link inside is removed as a link and never
    followed. Raises ``OSError`` when anything else stops it.
    """

    shutil.rmtree(path, onexc=_clear_read_only)


__all__ = ["ensure_private_directory", "ensure_private_file", "remove_tree"]
