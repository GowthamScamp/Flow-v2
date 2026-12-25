"""A command that names a path outside the workspace always asks (batch 6).

The owner's review (2026-11-08): the coding agent may reach only the folders
it was given. File tools are jailed (``sandbox/jail.py``); commands are not, so
any command whose arguments, ``--flag=value`` values or redirects name a path
beyond the workspace -- after following ``cd`` -- asks first in every mode,
Full auto included. Read-only modes refuse commands outright. These are real
Windows paths, not mocks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.tools.base import ApprovalMode
from app.tools.code.policy import Verdict, evaluate_command
from app.tools.code.run_command import RunCommandTool
from tests.test_command_policy import _Answers, _auto, _Recording

OUTSIDE = [
    r"type ..\..\secret.txt",
    "cat ../notes.txt",
    r"type C:\Windows\win.ini",
    r"dir D:\\",
    "cat ~/notes.txt",
    r"type %USERPROFILE%\notes.txt",
    "cat $HOME/notes.txt",
    r"Get-Content $env:USERPROFILE\notes.txt",
    r"cd .. && type notes.txt",
    r"cd src && type ..\..\notes.txt",
    "git -C ../other status",
    "git --git-dir=../other/.git log",
    r"grep -r token C:\Users",
    r"copy a.txt \\server\share\a.txt",
    r"type \\?\C:\Windows\win.ini",
    r"findstr /s token C:\Users\*.txt",
    "python tool.py --out=../../report.txt",
    "sort < ../input.txt",
    "ls /c/Users",
    # The shell did not go where the ``cd`` says, or came back.
    "cd no/such; cat ../../notes.txt",
    "cd no/such\ncat ../notes.txt",
    "cd no/such || cat ../notes.txt",
    "(cd src); cat ../notes.txt",
    "cd src | cat ../notes.txt",
    "cd src; cd -; cat ../notes.txt",
    "false && cd src; cat ../notes.txt",
]

INSIDE = [
    "dir /s /b",
    r"findstr /i token src\a.py",
    "cat src/a.py",
    r"cd src && type a.py",
    r"cd src && type ..\README.md",
    "cd src; cat ../README.md",
    "(cd src && cat ../README.md)",
    "mkdir -p new/deep && cd new/deep && cat ../../README.md",
    "git status",
    "npm test",
    "python -m pytest tests",
    "pytest > out.txt",
    "echo done > /dev/null",
    "git diff HEAD~1",
]


@pytest.mark.parametrize("command", OUTSIDE)
def test_a_command_naming_a_path_outside_always_asks(tmp_path: Path, command: str):
    (tmp_path / "src").mkdir()
    result = evaluate_command(command, workspace=tmp_path)
    assert result.verdict is not Verdict.ALLOW, command
    if result.verdict is Verdict.NEEDS_APPROVAL:
        assert result.always_ask, f"{command}: {result.reason}"


@pytest.mark.parametrize("command", INSIDE)
def test_a_command_inside_the_workspace_is_not_asked_for_it(
    tmp_path: Path, command: str
):
    (tmp_path / "src").mkdir()
    result = evaluate_command(command, workspace=tmp_path)
    assert "outside the workspace" not in result.reason, command


def test_the_workspace_by_its_full_path_is_inside():
    # Not under /tmp, which any command may use: on Linux tmp_path is there,
    # so its sibling would be allowed for that reason, not for being inside.
    workspace = Path.home() / "flow-policy-check" / "project"
    inside = workspace / "src" / "a.py"
    result = evaluate_command(f'type "{inside}"', workspace=workspace)
    assert "outside the workspace" not in result.reason
    # Going there by its full path leaves the command at the top of it.
    command = f'cd "{workspace.as_posix()}" && cat ../notes.txt'
    assert evaluate_command(command, workspace=workspace).always_ask
    sibling = workspace.parent / f"{workspace.name}-other" / "a.py"
    assert evaluate_command(f'type "{sibling}"', workspace=workspace).always_ask


@pytest.mark.asyncio
async def test_full_auto_still_asks_and_a_no_runs_nothing(tmp_path: Path):
    answers = _Answers(approved=False)
    box = _Recording()
    ctx = _auto(tmp_path, answers, box)
    ctx.permission_policy = {"shell_commands": "allow"}
    ctx.approval_mode = ApprovalMode.FULL
    ctx.allowed_commands = ()
    result = await RunCommandTool().execute(
        {"command": r"type C:\Windows\win.ini"}, ctx
    )
    assert not result.ok
    assert answers.seen and "outside the workspace" in answers.seen[0].detail
    assert box.calls == []


@pytest.mark.asyncio
async def test_an_always_allowed_prefix_does_not_cover_an_outside_path(
    tmp_path: Path,
):
    answers = _Answers(approved=False)
    box = _Recording()
    ctx = _auto(tmp_path, answers, box)
    ctx.allowed_commands = ("type",)
    result = await RunCommandTool().execute({"command": r"type ..\secret.txt"}, ctx)
    assert not result.ok
    assert answers.seen
    assert box.calls == []
