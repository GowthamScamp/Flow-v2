"""Folder and app grants: what the user let the agent touch, and for how long.

A grant is for this task, this chat, or always. Task and chat grants live in
memory and end with the task or the chat; only "always" grants are kept, in
settings v16 (``SettingsStore.save_access_grant``). The policy reads the
strongest grant that applies.

- A **folder** grant is Read, Edit, or Edit and run commands, and covers the
  folder and everything inside it.
- An **app** grant is Look, or Look and act. An app is known by its
  AppUserModelID when it has one, else by its executable's name.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

from .apps import AppIdentity

FolderLevel = Literal["read", "edit", "edit_commands"]
AppLevel = Literal["look", "act"]
Scope = Literal["task", "chat", "always"]
Kind = Literal["folder", "app"]

_FOLDER_ORDER: tuple[FolderLevel, ...] = ("read", "edit", "edit_commands")
_APP_ORDER: tuple[AppLevel, ...] = ("look", "act")


@dataclass(frozen=True)
class Grant:
    kind: Kind
    target: str
    level: str
    scope: Scope
    display_name: str = ""


class GrantRecordLike(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def kind(self) -> str: ...
    @property
    def target(self) -> str: ...
    @property
    def level(self) -> str: ...
    @property
    def display_name(self) -> str: ...


class GrantStore(Protocol):
    """The settings store's grant rows (settings/store.py, v16)."""

    def list_access_grants(self) -> Sequence[GrantRecordLike]: ...

    def keep_access_grant(
        self, kind: Kind, target: str, level: str, display_name: str
    ) -> None: ...

    def forget_access_grant(self, kind: Kind, target: str) -> bool: ...


def folder_key(path: str | os.PathLike[str]) -> str:
    """A folder as grants compare it: absolute, resolved, case-folded on
    Windows, without a trailing separator."""

    resolved = os.path.realpath(Path(path).expanduser())
    return os.path.normcase(resolved).rstrip("\\/") or resolved


def app_key(app: AppIdentity) -> str:
    """An app as grants know it: its AUMID, else its executable's name."""

    return (app.aumid or app.exe_name).lower()


def _inside(path_key: str, folder: str) -> bool:
    # A drive or file-system root ends in the separator already.
    return path_key == folder or path_key.startswith(folder.rstrip(os.sep) + os.sep)


class Grants:
    """One chat's grants: its own, its current task's, and the kept ones."""

    def __init__(self, store: GrantStore | None = None) -> None:
        self._store = store
        self._chat: list[Grant] = []
        self._task: list[Grant] = []

    def _kept(self) -> list[Grant]:
        if self._store is None:
            return []
        grants: list[Grant] = []
        for record in self._store.list_access_grants():
            if record.kind in ("folder", "app"):
                kind: Kind = "folder" if record.kind == "folder" else "app"
                grants.append(
                    Grant(
                        kind, record.target, record.level, "always", record.display_name
                    )
                )
        return grants

    def all(self) -> list[Grant]:
        return [*self._task, *self._chat, *self._kept()]

    def grant(
        self, kind: Kind, target: str, level: str, scope: Scope, display_name: str = ""
    ) -> Grant:
        valid = _FOLDER_ORDER if kind == "folder" else _APP_ORDER
        if level not in valid:
            raise ValueError(f"{level!r} is not a level for a {kind} grant")
        key = folder_key(target) if kind == "folder" else target.lower()
        grant = Grant(kind, key, level, scope, display_name)
        if scope == "always":
            if self._store is None:
                raise ValueError("there is nowhere to keep this grant")
            self._store.keep_access_grant(kind, key, level, display_name)
        else:
            held = self._task if scope == "task" else self._chat
            held[:] = [g for g in held if not (g.kind == kind and g.target == key)]
            held.append(grant)
        return grant

    def grant_app(self, app: AppIdentity, level: AppLevel, scope: Scope) -> Grant:
        return self.grant("app", app_key(app), level, scope, app.label)

    def grant_folder(
        self, folder: str | os.PathLike[str], level: FolderLevel, scope: Scope
    ) -> Grant:
        return self.grant("folder", os.fspath(folder), level, scope, os.fspath(folder))

    def revoke(self, kind: Kind, target: str) -> None:
        key = folder_key(target) if kind == "folder" else target.lower()
        for held in (self._task, self._chat):
            held[:] = [g for g in held if not (g.kind == kind and g.target == key)]
        if self._store is not None:
            self._store.forget_access_grant(kind, key)

    def end_task(self) -> None:
        """A task ended: its grants end with it."""

        self._task.clear()

    def app_level(self, app: AppIdentity) -> AppLevel | None:
        key = app_key(app)
        best: AppLevel | None = None
        for grant in self.all():
            if (
                grant.kind == "app"
                and grant.target == key
                and grant.level in _APP_ORDER
            ):
                level: AppLevel = "act" if grant.level == "act" else "look"
                if best is None or _APP_ORDER.index(level) > _APP_ORDER.index(best):
                    best = level
        return best

    def folder_level(self, path: str | os.PathLike[str]) -> FolderLevel | None:
        """The strongest grant over the folder that holds ``path``."""

        key = folder_key(path)
        best: FolderLevel | None = None
        for grant in self.all():
            if grant.kind != "folder" or not _inside(key, grant.target):
                continue
            level = grant.level
            if level not in _FOLDER_ORDER:
                continue
            typed: FolderLevel = (
                "edit_commands"
                if level == "edit_commands"
                else ("edit" if level == "edit" else "read")
            )
            if best is None or _FOLDER_ORDER.index(typed) > _FOLDER_ORDER.index(best):
                best = typed
        return best

    def folders(self) -> list[Grant]:
        return [grant for grant in self.all() if grant.kind == "folder"]


__all__ = [
    "AppLevel",
    "FolderLevel",
    "Grant",
    "GrantStore",
    "Grants",
    "Kind",
    "Scope",
    "app_key",
    "folder_key",
]
