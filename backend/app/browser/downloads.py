"""Where a download in Flow's browser lands.

Told to save into a folder, the browser replaces a file of the same name there without
a word: a page offering ``Budget.xlsx`` would replace the user's own. So it saves into
a folder of Flow's, under a name of its own, and a finished download moves to the
user's folder under a name that is free: ``Budget (1).xlsx``. What did not finish, or
was refused, never reaches the user's folder. On its way to another drive it is
``Budget.xlsx.part`` there, and that is all a Flow cut off meanwhile leaves behind.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from pathlib import Path

from ..text_safety import well_formed

#: Longer than any name a person gives a file, short enough for a deep folder.
_MAX_NAME = 150
#: The same in bytes, which is what Linux counts, with room for a number.
_MAX_NAME_BYTES = 230
#: A longer ending says nothing about what a file is.
_MAX_ENDING = 20
_NOT_IN_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEVICES = re.compile(
    r"^(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])\s*(\.|$)", re.IGNORECASE
)


def staged(folder: Path, guid: str) -> Path:
    """The browser's own file for the download ``guid``."""

    return folder / re.sub(r"[^A-Za-z0-9-]", "_", guid)


def clear(folder: Path) -> None:
    """Remove what earlier downloads left behind."""

    with contextlib.suppress(OSError):
        for entry in list(folder.iterdir()):
            with contextlib.suppress(OSError):
                entry.unlink()


def _too_long(name: str) -> bool:
    # Windows counts UTF-16 units: an emoji is two of them.
    return (
        len(name.encode("utf-16-le")) > 2 * _MAX_NAME
        or len(name.encode("utf-8")) > _MAX_NAME_BYTES
    )


def file_name(suggested: str) -> str:
    """The name a page gives its file, as one this computer can hold."""

    # Spaces singly, as Flow's notes write them: the model goes by the name it reads.
    name = " ".join(_NOT_IN_NAMES.sub("_", well_formed(suggested)).split())
    name = name.strip(" .") or "download"
    ending = Path(name).suffix
    if len(ending) > _MAX_ENDING:
        ending = ""
    stem = name.removesuffix(ending)[:_MAX_NAME]
    while _too_long(stem + ending):
        stem = stem[:-1]
    # Only now: what is cut off, or stripped, can leave a device's name.
    name = stem.rstrip(" .") + ending
    return f"_{name}" if _DEVICES.match(name) else name


def _take(folder: str, name: str) -> Path:
    """An empty file under ``name``, or the first name like it that is free.

    Taken by making it, so nothing can take it between a look and the move.
    """

    wanted, path, number = Path(name), Path(folder) / name, 0
    while True:
        try:
            path.open("xb").close()
            return path
        except OSError:
            # A folder of that name is "permission denied", not "it exists".
            if not os.path.lexists(path):
                raise
        number += 1
        path = Path(folder) / f"{wanted.stem} ({number}){wanted.suffix}"


def _move_onto(file: Path, taken: Path) -> None:
    try:
        os.replace(file, taken)
    except OSError:
        taken.unlink(missing_ok=True)
        raise


def move_in(file: Path, folder: str, suggested: str) -> Path:
    """Move ``file`` into ``folder`` under a free name, and say which."""

    name = file_name(suggested)
    target = _take(folder, name)
    try:
        _move_onto(file, target)
    except OSError:
        # Another drive: a file cannot be moved there, only copied. That takes
        # time, and until it is whole it must not look like the file.
        part = _take(folder, f"{name}.part")
        try:
            shutil.copy2(file, part)
            target = _take(folder, name)
            _move_onto(part, target)
        except OSError:
            part.unlink(missing_ok=True)
            raise
        with contextlib.suppress(OSError):
            file.unlink()
    return target


__all__ = ["clear", "file_name", "move_in", "staged"]
