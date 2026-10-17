"""Directory links a test can make without elevation, on every platform."""

from __future__ import annotations

import os
from pathlib import Path


def directory_link(target: Path, link: Path) -> None:
    """Point ``link`` at the directory ``target``.

    Windows gets a junction, which any user may create (a symlink needs
    Developer Mode or elevation), and is what ``mklink /J`` and ``npm link``
    make there. Everywhere else, a directory symlink.
    """

    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)
