"""A project's own slash commands."""

from __future__ import annotations

import contextlib
import os
from pathlib import Path

import pytest

from app.custom_commands import MAX_COMMANDS, discover_commands
from tests.links import directory_link


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_a_file_becomes_a_command_described_by_its_front_matter(tmp_path: Path) -> None:
    _write(
        tmp_path,
        ".codechat/commands/ship-it.md",
        "---\ndescription: Prepare a release\n---\nBump the version for $ARGUMENTS.\n",
    )
    [command] = discover_commands(tmp_path)
    assert command.name == "ship-it"
    assert command.description == "Prepare a release"
    assert command.body == "Bump the version for $ARGUMENTS."


def test_without_front_matter_the_first_line_describes_it(tmp_path: Path) -> None:
    _write(tmp_path, ".claude/commands/fixup.md", "# Tidy the imports\n\nDo it well.")
    [command] = discover_commands(tmp_path)
    assert command.description == "Tidy the imports"


def test_the_first_folder_wins_a_name(tmp_path: Path) -> None:
    _write(tmp_path, ".codechat/commands/same.md", "ours")
    _write(tmp_path, ".claude/commands/same.md", "theirs")
    _write(tmp_path, ".claude/commands/other.md", "other")
    commands = {command.name: command.body for command in discover_commands(tmp_path)}
    assert commands == {"same": "ours", "other": "other"}


@pytest.mark.parametrize("name", ["Has Space", "UPPER", "../escape", ".hidden"])
def test_a_name_that_is_not_a_command_is_left_out(tmp_path: Path, name: str) -> None:
    folder = tmp_path / ".codechat" / "commands"
    folder.mkdir(parents=True)
    (folder / "ok.md").write_text("fine", encoding="utf-8")
    # A name like ../escape may not even be a file this machine will make.
    with contextlib.suppress(OSError):
        (folder / f"{name}.md").write_text("no", encoding="utf-8")
    assert [command.name for command in discover_commands(tmp_path)] == ["ok"]


def test_an_empty_file_is_no_command(tmp_path: Path) -> None:
    _write(tmp_path, ".codechat/commands/empty.md", "   \n")
    assert discover_commands(tmp_path) == []


def test_a_project_without_any_has_none(tmp_path: Path) -> None:
    assert discover_commands(tmp_path) == []


def test_there_is_a_limit_on_how_many(tmp_path: Path) -> None:
    for number in range(MAX_COMMANDS + 5):
        _write(tmp_path, f".codechat/commands/c{number:03}.md", "x")
    assert len(discover_commands(tmp_path)) == MAX_COMMANDS


def test_a_linked_file_is_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("from elsewhere", encoding="utf-8")
    project = tmp_path / "project"
    folder = project / ".codechat" / "commands"
    folder.mkdir(parents=True)
    try:
        os.symlink(outside, folder / "linked.md")
    except OSError:
        pytest.skip("this machine cannot make symlinks without elevation")
    assert discover_commands(project) == []


def test_a_linked_folder_is_not_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.md").write_text("from elsewhere", encoding="utf-8")
    project = tmp_path / "project"
    (project / ".codechat").mkdir(parents=True)
    # A junction on Windows, which anyone may make: a symlink there needs
    # elevation, and the test was skipped on every ordinary machine.
    directory_link(outside, project / ".codechat" / "commands")
    assert discover_commands(project) == []
