"""A project's own slash commands: Markdown files that become prompts.

``.codechat/commands/review-api.md`` is ``/review-api``, and ``.claude/commands`` is
read too, so a project already set up for that works here. What such a file says only
reaches the model when the person chooses that command, and it goes through the same
approvals as anything they type. Links are not followed, so a command is always the
project's.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

#: Looked at in this order; the first command of a name wins.
COMMAND_FOLDERS = (".codechat/commands", ".claude/commands")
MAX_COMMANDS = 50
_MAX_FILE_CHARS = 32_000
_MAX_DESCRIPTION_CHARS = 80
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
_FRONT_MATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)
_DESCRIPTION = re.compile(r"^description:\s*(.+?)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class CustomCommand:
    name: str
    description: str
    body: str


def _parsed(text: str) -> tuple[str, str]:
    """A file's description, from its front matter or its first line, and its prompt."""

    description = ""
    body = text
    front = _FRONT_MATTER.match(text)
    if front:
        body = text[front.end() :]
        found = _DESCRIPTION.search(front.group(1))
        if found:
            description = found.group(1).strip("\"'")
    if not description:
        first = next((line for line in body.splitlines() if line.strip()), "")
        description = first.lstrip("# ").strip()
    return description[:_MAX_DESCRIPTION_CHARS], body.strip()


def discover_commands(root: Path) -> list[CustomCommand]:
    """The commands this workspace declares, sorted by name."""

    found: dict[str, CustomCommand] = {}
    for folder in COMMAND_FOLDERS:
        directory = root / folder
        try:
            # Each step of the way: a linked folder could be anywhere on the machine.
            if (
                any(
                    part.is_symlink() or part.is_junction()
                    for part in (root / folder.split("/")[0], directory)
                )
                or not directory.is_dir()
            ):
                continue
            files = sorted(directory.glob("*.md"))
        except OSError:
            continue
        for path in files:
            name = path.stem
            if name in found or not _NAME.fullmatch(name):
                continue
            try:
                if path.is_symlink() or not path.is_file():
                    continue
                # "utf-8-sig": Notepad's byte order mark hid the front matter.
                with path.open(encoding="utf-8-sig", errors="replace") as file:
                    text = file.read(_MAX_FILE_CHARS)
            except OSError:
                continue
            description, body = _parsed(text)
            if body:
                found[name] = CustomCommand(name, description, body)
    return [found[name] for name in sorted(found)][:MAX_COMMANDS]


__all__ = ["COMMAND_FOLDERS", "MAX_COMMANDS", "CustomCommand", "discover_commands"]
