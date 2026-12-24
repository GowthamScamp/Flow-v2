"""Where a download in Flow's browser lands.

Told to save into a folder, the browser replaces a file of the same name there without
a word: a page offering ``Budget.xlsx`` would replace the user's own. So it saves into
a folder of Flow's, under a name of its own, and a finished download moves to the
user's folder under a name that is free: ``Budget (1).xlsx``. What did not finish, or
was refused, never reaches the user's folder.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
from itertools import count
from pathlib import Path

#: Longer than any name a person gives a file, short enough for a deep folder.
_MAX_NAME = 150
_NOT_IN_NAMES = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_DEVICES = re.compile(r"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)", re.IGNORECASE)


def staged(folder: Path, guid: str) -> Path:
    """The browser's own file for the download ``guid``."""

    return folder / re.sub(r"[^A-Za-z0-9-]", "_", guid)


def clear(folder: Path) -> None:
    """Remove what earlier downloads left behind."""

    with contextlib.suppress(OSError):
        for entry in list(folder.iterdir()):
            with contextlib.suppress(OSError):
                entry.unlink()


def file_name(suggested: str) -> str:
    """The name a page gives its file, as one this computer can hold."""

    name = _NOT_IN_NAMES.sub("_", suggested).strip(" .") or "download"
    if _DEVICES.match(name):
        name = f"_{name}"
    path = Path(name)
    room = max(1, _MAX_NAME - len(path.suffix))
    return f"{path.stem[:room].rstrip(' .')}{path.suffix}"[:_MAX_NAME]


def move_in(file: Path, folder: str, suggested: str) -> Path:
    """Move ``file`` into ``folder`` under a free name, and say which."""

    name = Path(file_name(suggested))
    for number in count():
        extra = f" ({number})" if number else ""
        target = Path(folder) / f"{name.stem}{extra}{name.suffix}"
        try:
            # Taken by making it, so nothing can take it between a look and the move.
            target.open("xb").close()
        except FileExistsError:
            continue
        break
    try:
        os.replace(file, target)
    except OSError:
        # Another drive: a file cannot be moved there, only copied.
        try:
            shutil.copy2(file, target)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        with contextlib.suppress(OSError):
            file.unlink()
    return target


__all__ = ["clear", "file_name", "move_in", "staged"]
