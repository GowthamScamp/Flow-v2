"""Where an Office tool may read or write: the folders the user shared.

With folder grants (access/grants.py), a path must be inside a granted folder:
at least Read to read it, at least Edit to write it. A relative path is taken
from the task's folder (``ctx.workspace_dir``), or from the one granted folder
when there is just one. Without any folder grant, the tools are held to
``ctx.workspace_dir`` as the coding tools are, through the same jail
(sandbox/jail.py); with neither, there is nowhere to work and they say so.

Either way the path is resolved to its real location first, following links
and junctions, so a link inside a shared folder cannot lead out of it, and a
write checks again just before the file lands (``confirm_place``).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from ...sandbox.jail import JailError, ensure_still_in_jail, resolve_in_jail
from ..base import ToolContext

if TYPE_CHECKING:
    from ...access.grants import Grant

Need = Literal["read", "edit"]

_RANK = {"read": 0, "edit": 1, "edit_commands": 2}
_DRIVE_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
#: How many shared folders a message names.
_NAMED = 5


@dataclass(frozen=True)
class Place:
    """A resolved file location and the folder it was checked against."""

    #: The real path.
    path: Path
    #: The shared folder (or workspace) the path is inside: the jail that the
    #: last check before a write uses.
    root: Path
    #: How messages name the file.
    shown: str
    #: Whether a folder grant allowed it (otherwise the workspace did).
    granted: bool


class PlaceRefused(Exception):
    """The path may not be used; the message is for the model.

    ``denied`` marks a refusal by the permission layer (no grant, too low a
    grant, outside the workspace) rather than a path the model can fix.
    """

    def __init__(self, message: str, *, denied: bool = True) -> None:
        super().__init__(message)
        self.denied = denied


def place_for(ctx: ToolContext, requested: str, need: Need) -> Place:
    """Resolve ``requested`` for reading or for writing, or raise PlaceRefused."""

    text = requested.strip()
    if not text:
        raise PlaceRefused("Give the path of the file.", denied=False)
    folders = _folders(ctx)
    if not folders:
        return _in_workspace(ctx, text)
    return _in_grants(ctx, text, need, folders)


def confirm_place(ctx: ToolContext, place: Place, need: Need) -> None:
    """Check again, just before a write lands, that it still may: the grant
    may have ended while the user was being asked, or a link changed."""

    if place.granted:
        level = ctx.grants.folder_level(place.path) if ctx.grants else None
        if level is None or _RANK.get(level, -1) < _RANK[need]:
            raise PlaceRefused(
                f"Access to the folder that holds {place.shown} has ended, so it "
                "was not written."
            )
    try:
        ensure_still_in_jail(place.root, place.path)
    except JailError as exc:
        raise PlaceRefused(str(exc)) from exc


def _folders(ctx: ToolContext) -> list[Grant]:
    if ctx.grants is None:
        return []
    return list(ctx.grants.folders())


def _in_workspace(ctx: ToolContext, text: str) -> Place:
    if not ctx.workspace_dir:
        raise PlaceRefused(
            "No folder is shared with Flow yet. Ask the user to share the folder "
            "that holds the file."
        )
    root = Path(ctx.workspace_dir)
    try:
        path = resolve_in_jail(root, text)
    except JailError as exc:
        raise PlaceRefused(str(exc)) from exc
    try:
        shown = path.relative_to(Path(os.path.realpath(root))).as_posix()
    except ValueError:
        shown = str(path)
    return Place(path, root, shown or path.name, granted=False)


def _in_grants(ctx: ToolContext, text: str, need: Need, folders: list[Grant]) -> Place:
    from ...access.grants import folder_key

    expanded = os.path.expanduser(text)
    if not (os.path.isabs(expanded) or _DRIVE_ABSOLUTE.match(expanded)):
        base = ctx.workspace_dir or (folders[0].target if len(folders) == 1 else None)
        if base is None:
            raise PlaceRefused(
                f"Give the full path of {text}: more than one folder is shared "
                f"({_names(folders)}).",
                denied=False,
            )
        expanded = os.path.join(os.fspath(base), expanded)
    key = folder_key(expanded)
    grants = ctx.grants
    level = grants.folder_level(expanded) if grants is not None else None
    if level is None:
        raise PlaceRefused(
            f"{text} is not in a folder shared with Flow ({_names(folders)}). Ask "
            "the user to share the folder that holds it."
        )
    if _RANK.get(level, -1) < _RANK[need]:
        raise PlaceRefused(
            f"The folder that holds {text} is shared for reading only. Writing "
            "there needs Edit access, which the user can give."
        )
    root = _granting_folder(folders, key, need)
    if root is None:
        raise PlaceRefused(f"{text} is not in a folder shared with Flow.")
    try:
        path = resolve_in_jail(root, expanded)
    except JailError as exc:
        raise PlaceRefused(str(exc)) from exc
    # The jail treats some paths (a UNC path, a drive-relative one) as relative
    # to the folder; the file must be the one the grant was checked for.
    if folder_key(path) != key:
        raise PlaceRefused(
            f"Flow could not resolve {text} safely. Give its full path, such as "
            "C:\\Users\\name\\Documents\\file.docx."
        )
    return Place(path, Path(root), str(path), granted=True)


def _granting_folder(folders: list[Grant], key: str, need: Need) -> str | None:
    """The innermost granted folder holding ``key`` with at least ``need``."""

    best: str | None = None
    for grant in folders:
        if _RANK.get(grant.level, -1) < _RANK[need]:
            continue
        folder = grant.target
        inside = key == folder or key.startswith(folder.rstrip("\\/") + os.sep)
        if inside and (best is None or len(folder) > len(best)):
            best = folder
    return best


def _names(folders: list[Grant]) -> str:
    names = [grant.display_name or grant.target for grant in folders[:_NAMED]]
    more = len(folders) - len(names)
    return "shared: " + "; ".join(names) + (f"; and {more} more" if more else "")


__all__ = ["Need", "Place", "PlaceRefused", "confirm_place", "place_for"]
