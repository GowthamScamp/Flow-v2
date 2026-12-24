"""Where an Office tool may read or write: the folders the user granted.

A path must be inside a folder granted through ``ctx.grants``
(access/grants.py): Read or more to read it, Edit or more to write it. A
relative path is taken from the task's folder (``ctx.workspace_dir``), or from
the one granted folder when there is just one.

When no grant covers the path, or only Read does and the tool would write,
the user is asked (``ctx.approve``). The card offers to grant the folder that
holds the file, for this task or always; approving without a grant covers
this one call. A permission mode that denies the capability refuses outright,
and the read-only mode asks before every write.

The path is resolved to its real location first, following links and
junctions, so a link inside a granted folder cannot lead out of it, and a
write checks again just before the file lands (``confirm_place``).
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from ...sandbox.jail import JailError, ensure_still_in_jail, resolve_in_jail
from ..base import ApprovalMode, ApprovalRequest, ToolContext

if TYPE_CHECKING:
    from ...access.grants import Grant, Grants, Scope

Need = Literal["read", "edit"]

_RANK = {"read": 0, "edit": 1, "edit_commands": 2}
_DRIVE_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
_CAPABILITY: dict[Need, str] = {"read": "filesystem_read", "edit": "filesystem_write"}
#: What the approval card may grant with its answer.
OFFERS: dict[Need, tuple[str, str]] = {
    "read": ("read_task", "read_always"),
    "edit": ("edit_task", "edit_always"),
}
#: How many granted folders a message names.
_NAMED = 5


@dataclass(frozen=True)
class Place:
    """A resolved file location and the folder it was checked against."""

    #: The real path.
    path: Path
    #: The folder the path was allowed in: the jail the last check before a
    #: write uses.
    root: Path
    #: How messages name the file.
    shown: str
    #: A grant covers it (False: the user allowed this one call).
    granted: bool


class PlaceRefused(Exception):
    """The path may not be used; the message is for the model.

    ``denied`` marks a refusal by the user or the permission layer rather than
    a path the model can fix.
    """

    def __init__(self, message: str, *, denied: bool = True) -> None:
        super().__init__(message)
        self.denied = denied


def _grants(ctx: ToolContext) -> Grants:
    if ctx.grants is None:
        from ...access.grants import Grants

        ctx.grants = Grants()
    return ctx.grants


def locate(ctx: ToolContext, requested: str) -> Path:
    """The real path ``requested`` names, before any permission is checked."""

    text = requested.strip().strip('"')
    if not text:
        raise PlaceRefused("Give the path of the file.", denied=False)
    # Windows reads "\\/" and "/\\" as the start of a network path too, and
    # resolving one contacts that computer.
    if text.replace("/", "\\").startswith("\\\\"):
        raise PlaceRefused(
            "Flow works with files on this computer; network paths are not supported.",
            denied=False,
        )
    expanded = os.path.expanduser(text)
    if not (os.path.isabs(expanded) or _DRIVE_ABSOLUTE.match(expanded)):
        folders = _grants(ctx).folders()
        base = ctx.workspace_dir or (folders[0].target if len(folders) == 1 else None)
        if base is None:
            raise PlaceRefused(
                f"Give the full path of {text}, such as "
                "C:\\Users\\name\\Documents\\file.docx"
                + (f" ({_names(folders)})." if folders else "."),
                denied=False,
            )
        expanded = os.path.join(os.fspath(base), expanded)
    anchor = Path(expanded).anchor or os.sep
    try:
        # From the drive's root: refuses alternate data streams and device
        # names, and follows links and junctions to the real file.
        return resolve_in_jail(anchor, expanded)
    except JailError as exc:
        raise PlaceRefused(str(exc), denied=False) from exc


async def place_for(
    ctx: ToolContext, requested: str, need: Need, *, tool_name: str
) -> Place:
    """Resolve ``requested`` for reading or writing, asking the user when no
    grant covers it. Raises PlaceRefused."""

    path = locate(ctx, requested)
    capability = _CAPABILITY[need]
    if ctx.permission(capability) == "deny":
        raise PlaceRefused(
            f"{tool_name} refused: the '{capability}' capability is denied for "
            "this task."
        )
    grants = _grants(ctx)
    level = grants.folder_level(path)
    root = _granting_folder(grants.folders(), path, need)
    if level is not None and _RANK.get(level, -1) >= _RANK[need] and root is not None:
        if need == "edit" and ctx.approval_mode == ApprovalMode.READ_ONLY:
            await _ask(ctx, path, need, tool_name, level, offers=())
        return Place(path, Path(root), str(path), granted=True)
    return await _ask(ctx, path, need, tool_name, level, offers=OFFERS[need])


async def _ask(
    ctx: ToolContext,
    path: Path,
    need: Need,
    tool_name: str,
    level: str | None,
    *,
    offers: tuple[str, ...],
) -> Place:
    folder = path.parent
    verb = "read" if need == "read" else "change"
    if not offers:
        why = "This permission mode asks before Flow writes a file."
    elif level == "read":
        why = "The folder is shared with Flow for reading only."
    else:
        why = "This folder is not shared with Flow."
    answer = await ctx.approve(
        ApprovalRequest(
            kind=_CAPABILITY[need],
            summary=(
                f"Let Flow {verb} files in {folder}"
                if offers
                else f"Let Flow write {path.name}"
            ),
            detail=(
                f"{tool_name} wants to {'read' if need == 'read' else 'write'} "
                f"{path}. {why}"
                + (
                    " Allow it once, or share the folder for this task or always."
                    if offers
                    else ""
                )
            ),
            tool_call_id=ctx.current_tool_call_id,
            tool_name=tool_name,
            risk_tags=("outside_grants",) if offers else (),
            source="files",
            offers=offers,
        )
    )
    ctx.current_decided_by = "timeout" if answer.timed_out else "user"
    if not answer.approved:
        ctx.current_decision = "timed_out" if answer.timed_out else "rejected"
        note = f" The user said: {answer.note}" if answer.note else ""
        raise PlaceRefused(f"The user did not allow Flow to {verb} {path}.{note}")
    ctx.current_decision = "approved"
    granted = False
    chosen = answer.grant
    if chosen is not None and chosen in offers:
        scope: Scope = "always" if chosen.endswith("_always") else "task"
        grants = _grants(ctx)
        try:
            grants.grant_folder(folder, need, scope)
        except ValueError:
            # Nowhere to keep it for good: it lasts for this chat.
            grants.grant_folder(folder, need, "chat")
        granted = True
    return Place(path, folder, str(path), granted=granted)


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


def _granting_folder(folders: list[Grant], path: Path, need: Need) -> str | None:
    """The innermost granted folder holding ``path`` with at least ``need``."""

    from ...access.grants import folder_key

    key = folder_key(path)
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


__all__ = [
    "OFFERS",
    "Need",
    "Place",
    "PlaceRefused",
    "confirm_place",
    "locate",
    "place_for",
]
