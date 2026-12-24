"""The version of a document from before Flow changed it.

Code's edits can be rolled back from a snapshot. A document changed in Work had
nothing: once Word's file was written over, what it held was gone. So the old file
is copied into Flow's own folder first, and the change does not happen when that
copy cannot be made.

Kept for ``KEEP_DAYS``, oldest removed first past ``MAX_BYTES``.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
import uuid
from pathlib import Path

from ... import config as config_module

KEEP_DAYS = 30
MAX_BYTES = 1024 * 1024 * 1024
#: Longest part of the document's name kept in the copy's; Windows paths are short.
_MAX_STEM = 80

_log = logging.getLogger(__name__)


def _root() -> Path:
    return config_module.config.data_dir / "previous-versions"


def keep_previous(path: Path) -> tuple[Path, str]:
    """Copy what ``path`` holds now: where the copy is, and its SHA-256.

    Raises ``OSError`` when it could not be made: the caller must then leave the
    document alone.
    """

    root = _root()
    if root.is_symlink() or root.is_junction():
        raise OSError("the folder for previous versions must not be a link")
    folder = root / time.strftime("%Y-%m-%d")
    folder.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%H-%M-%S")
    kept = folder / (
        f"{path.stem[:_MAX_STEM].rstrip(' .')} ({stamp} {uuid.uuid4().hex[:6]})"
        f"{path.suffix}"
    )
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source, kept.open("xb") as handle:
            os.chmod(kept, 0o600)
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        kept.unlink(missing_ok=True)
        raise
    try:
        _prune(root, newest=kept)
    except OSError:
        # Tidying is for next time; the copy that matters is made.
        _log.info("Could not tidy previous versions", exc_info=True)
    return kept, digest.hexdigest()


def _prune(root: Path, *, newest: Path) -> None:
    cutoff = time.time() - KEEP_DAYS * 86_400
    files: list[tuple[float, int, Path]] = []
    for folder in root.iterdir():
        if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
            continue
        for item in folder.iterdir():
            if item == newest or item.is_symlink() or not item.is_file():
                continue
            stat = item.stat()
            files.append((stat.st_mtime, stat.st_size, item))
    total = newest.stat().st_size + sum(size for _, size, _ in files)
    for modified, size, item in sorted(files):
        if modified >= cutoff and total <= MAX_BYTES:
            break
        item.unlink(missing_ok=True)
        total -= size
        if not any(item.parent.iterdir()):
            item.parent.rmdir()
