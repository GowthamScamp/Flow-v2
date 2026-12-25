"""Which folder each command in a line runs in.

The rules took every ``cd`` at its word. But ``cd app; cat .env*`` stays where it was
when there is no ``app``, and neither ``(cd src)`` nor ``cd src | sort`` moves what
comes after it. So a file was looked for in the wrong folder, and ``cd no/such; cat
../../x`` left the workspace without a question.

Where it cannot be told, the answer is every folder the command may run in, and the
caller asks if any of them calls for it.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from pathlib import Path

from ...sandbox.shell import host_shell
from .shell_parse import ParsedCommand, SimpleCommand

_ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
#: Words before a program that leave it the program: ``then cat x``, ``command cat x``.
_BEFORE_A_PROGRAM = frozenset(
    {
        "!",
        "command",
        "do",
        "elif",
        "else",
        "env",
        "exec",
        "if",
        "nohup",
        "then",
        "time",
        "until",
        "while",
        "{",
    }
)
GOES = frozenset({"cd", "chdir", "push-location", "pushd", "set-location", "sl"})
_GOES_BACK = frozenset({"pop-location", "popd"})


def program_of(item: SimpleCommand) -> tuple[str, list[str]]:
    """The program a command starts, without its folder and ``.exe``, and its
    arguments. ``("", [])`` when it starts none."""

    words = list(item.words)
    while words and (words[0] in _BEFORE_A_PROGRAM or _ASSIGNMENT.match(words[0])):
        words.pop(0)
    if not words:
        return "", []
    # PowerShell's ``{rm x}`` starts with the brace.
    first = words[0].removeprefix("{") or words[0]
    name = re.split(r"[\\/]", first)[-1].lower().removesuffix(".exe")
    return name, words[1:]


def place_in_workspace(word: str, folder: str, workspace: Path | None) -> str | None:
    """A path a command names, from the workspace down. None: not in it."""

    text = word.replace("\\", "/")
    if os.name == "nt" and re.match(r"^/[a-z]/", text, re.IGNORECASE):
        text = f"{text[1]}:{text[2:]}"
    root = workspace.as_posix().rstrip("/") + "/" if workspace else ""
    if root and text.lower().startswith(root.lower()):
        text = text[len(root) :]
    elif text.startswith("/") or re.match(r"^[a-z]:", text, re.IGNORECASE):
        return None if text.lower() + "/" != root.lower() else ""
    else:
        text = f"{folder}/{text}"
    parts: list[str] = []
    for part in text.split("/"):
        if part == ".." and parts:
            parts.pop()
        elif part not in {"", ".", ".."}:
            parts.append(part)
    return "/".join(parts)


def _all(*several: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(place for places in several for place in places))


class _Folders:
    """Where a shell is, and each one started inside it: ``( )``, ``$( )``."""

    def __init__(self, workspace: Path | None) -> None:
        self._workspace = workspace
        #: PowerShell has no shells inside a shell: a ``cd`` in one lasts.
        self._lasts = host_shell().kind == "powershell"
        self._at: dict[tuple[int, ...], tuple[str, ...]] = {(): ("",)}
        #: Where it still is if its last ``cd`` did not work out, or never ran. What
        #: follows with ``&&`` runs only if it did.
        self._or: dict[tuple[int, ...], tuple[str, ...]] = {}
        self._been: tuple[str, ...] = ("",)

    def before(self, item: SimpleCommand) -> tuple[str, ...]:
        """Where this command runs. Ask for each in turn, then ``follow`` it."""

        shell = item.shells
        if shell not in self._at:
            around = shell
            while around not in self._at:
                around = around[:-1]
            self._at[shell] = _all(self._or.get(around, ()), self._at[around])
        elif item.before != "&&" and shell in self._or:
            self._at[shell] = _all(self._or.pop(shell), self._at[shell])
        return self._at[shell]

    def follow(self, item: SimpleCommand) -> None:
        """Move where this command moves the shell to, if it does."""

        shell, here = item.shells, self._at[item.shells]
        program, words = program_of(item)
        named = [word for word in words if not word.startswith("-")]
        if program in _GOES_BACK or (
            program in GOES and (item.expands or "-" in words)
        ):
            there, sure = _all(here, self._been), True
        elif program in GOES and named:
            there = _all(
                place_in_workspace(named[-1], folder, self._workspace) or ""
                for folder in here
            )
            sure = (
                len(named) == 1
                and item.before not in {"&&", "||"}
                and all(self._is_folder(place) for place in there)
            )
        else:
            return
        self._been = _all(self._been, there)
        if item.piped or item.after in {"|", "|&", "&"}:
            # Each side of a pipe is a shell of its own.
            if self._lasts:
                self._at[shell] = _all(here, there)
        else:
            self._at[shell] = there
            if sure:
                self._or.pop(shell, None)
            else:
                self._or[shell] = _all(self._or.get(shell, ()), here)
        if self._lasts:
            for length in range(len(shell)):
                around = shell[:length]
                if around in self._at:
                    self._at[around] = _all(self._at[around], there)

    def _is_folder(self, place: str) -> bool:
        return self._workspace is None or (self._workspace / place).is_dir()


def where_each_runs(
    parsed: ParsedCommand, workspace: Path | None
) -> list[tuple[SimpleCommand, tuple[str, ...]]]:
    """Every command with the folders it may run in, from the workspace down."""

    folders = _Folders(workspace)
    placed: list[tuple[SimpleCommand, tuple[str, ...]]] = []
    for item in parsed.commands:
        placed.append((item, folders.before(item)))
        folders.follow(item)
    return placed


__all__ = ["GOES", "place_in_workspace", "program_of", "where_each_runs"]
