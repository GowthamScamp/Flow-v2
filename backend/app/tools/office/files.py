"""Reading an Office file within bounds, and writing one atomically.

An Office file is a zip of XML parts, so a small file can inflate into far
more XML than it looks: its parts are counted and measured before any parser
sees them. A write goes to a temporary file in the same folder and replaces
the target in one step, only if the target is still what it was when the
write was prepared (tools/code/diff.py does the same for text).
"""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from ...sandbox.jail import ensure_still_in_jail
from ..code.diff import (
    WriteConflictError,
    discard_temporary,
    replace_checked,
    settle_mode,
)

#: The largest Office or PDF file the tools open.
MAX_FILE_BYTES = 64 * 1024 * 1024
#: What an Office file's parts may inflate to, and how many there may be.
MAX_INFLATED_BYTES = 256 * 1024 * 1024
MAX_PARTS = 10_000
#: How a file starts that is not a zip but Office's older container: what Word and
#: Excel wrap a password-protected document in, whatever its name ends with.
_OLD_CONTAINER = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class OfficeFileError(Exception):
    """The file cannot be used; the message says why."""


@dataclass(frozen=True)
class Snapshot:
    """What a path held when a write was prepared."""

    exists: bool
    sha256: str | None = None
    size: int = 0


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_bounded(path: Path, limit: int = MAX_FILE_BYTES) -> bytes:
    """The file's bytes, refusing one larger than ``limit``."""

    size = path.stat().st_size
    if size > limit:
        raise OfficeFileError(
            f"it is {size / (1024 * 1024):.0f} MB; Flow opens files up to "
            f"{limit // (1024 * 1024)} MB"
        )
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise OfficeFileError(f"it is larger than {limit // (1024 * 1024)} MB")
    return data


def check_package(data: bytes) -> None:
    """Refuse a zip that is not one, or that would inflate past the bounds."""

    if data.startswith(_OLD_CONTAINER):
        raise OfficeFileError(
            "it is protected with a password, or saved in an older Office format. "
            "The user can save a copy without the password, in the newer format"
        )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            parts = archive.infolist()
    except (zipfile.BadZipFile, ValueError) as exc:
        raise OfficeFileError("it is damaged or not really an Office file") from exc
    if len(parts) > MAX_PARTS:
        raise OfficeFileError(f"it holds more than {MAX_PARTS:,} parts")
    if sum(part.file_size for part in parts) > MAX_INFLATED_BYTES:
        raise OfficeFileError(
            f"it expands to more than {MAX_INFLATED_BYTES // (1024 * 1024)} MB"
        )


def snapshot(path: Path) -> Snapshot:
    """What ``path`` holds now."""

    if not path.exists():
        return Snapshot(exists=False)
    if path.is_dir():
        raise OfficeFileError("it is a folder")
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return Snapshot(exists=True, sha256=digest.hexdigest(), size=size)


def atomic_write_bytes(
    path: Path, data: bytes, *, expected: Snapshot, root: Path
) -> str:
    """Replace ``path`` with ``data`` if it still matches ``expected``.

    The path is confirmed inside ``root`` just before the rename, closing the
    window between resolving it and writing. Returns the new SHA-256.
    """

    if snapshot(path) != expected:
        raise WriteConflictError("the file changed after the write was prepared")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{path.name}.flow-", suffix=".tmp", dir=path.parent
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        settle_mode(temp_path, path)

        def still_right() -> None:
            # Again just before the rename: the user may have saved the file in
            # Office while the approval was open.
            if snapshot(path) != expected:
                raise WriteConflictError(
                    "the file changed after the write was prepared"
                )
            ensure_still_in_jail(root, path)

        replace_checked(temp_path, path, still_right)
        return sha256_bytes(data)
    finally:
        discard_temporary(temp_path)


__all__ = [
    "MAX_FILE_BYTES",
    "OfficeFileError",
    "Snapshot",
    "atomic_write_bytes",
    "check_package",
    "read_bounded",
    "sha256_bytes",
    "snapshot",
]
