"""Tests and checks run with the project's own Python when it has one.

``python`` on PATH is whatever was installed first, without the project's packages:
its tests then failed on their imports, and the agent set out to fix them.
"""

from __future__ import annotations

import os
import subprocess
import sys
import venv
from pathlib import Path

import pytest

from app.agent.coding_run import CodingRun, VerifySetup
from app.agent.flags import HarnessFlags
from app.agent.loop import AgentLoop
from app.agent.verify import detect_checks
from app.llm.mock_client import MockLLMClient
from app.sandbox import local_sandbox as local_sandbox_module
from app.sandbox.base import ExecResult
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.shell import POWERSHELL, Shell, host_shell
from app.tools.base import (
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    ToolContext,
)
from app.tools.code.policy import command_allowlisted
from app.tools.code.project_python import project_python
from app.tools.code.run_tests import RunTestsTool, looks_like_test_command
from app.tools.registry import ToolRegistry

WINDOWS = os.name == "nt"
PROGRAM = "Scripts/python.exe" if WINDOWS else "bin/python"
PACKAGES = "Lib/site-packages" if WINDOWS else "lib/python3.12/site-packages"


def _environment(root: Path, *modules: str, name: str = ".venv") -> Path:
    folder = root / name
    program = folder / PROGRAM
    program.parent.mkdir(parents=True)
    program.write_text("", encoding="utf-8")
    (folder / "pyvenv.cfg").write_text("home = /usr/bin\n", encoding="utf-8")
    for module in modules:
        (folder / PACKAGES / module).mkdir(parents=True)
    return folder


def _link(link: Path, target: Path) -> None:
    """A folder that is somewhere else: a junction on Windows, which needs no right."""

    if WINDOWS:
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            check=True,
            capture_output=True,
        )
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("name", [".venv", "venv"])
def test_the_projects_environment_is_used(tmp_path: Path, name: str) -> None:
    _environment(tmp_path, "pytest", name=name)
    assert project_python(tmp_path, tmp_path, "pytest") == f"{name}/{PROGRAM}"


def test_without_one_it_is_python_as_before(tmp_path: Path) -> None:
    assert project_python(tmp_path, tmp_path, "pytest") == "python"
    # A folder that only has the name.
    (tmp_path / ".venv").mkdir()
    assert project_python(tmp_path, tmp_path, "pytest") == "python"


def test_an_environment_without_the_tool_is_not_worse_than_before(
    tmp_path: Path,
) -> None:
    # A ruff installed for the user keeps working beside a project without one.
    _environment(tmp_path, "pytest")
    assert project_python(tmp_path, tmp_path, "ruff") == "python"
    assert project_python(tmp_path, tmp_path) == f".venv/{PROGRAM}"


def test_an_environment_outside_the_workspace_is_not_used(tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere"
    _environment(outside, "pytest")
    workspace = tmp_path / "project"
    workspace.mkdir()
    _link(workspace / ".venv", outside / ".venv")
    assert (workspace / ".venv" / PROGRAM).is_file()
    assert project_python(workspace, workspace, "pytest") == "python"


@pytest.mark.skipif(WINDOWS, reason="a Linux environment links to the system's Python")
def test_the_link_a_linux_environment_makes_to_python_is_fine(tmp_path: Path) -> None:
    folder = _environment(tmp_path, "pytest")
    (folder / PROGRAM).unlink()
    (folder / PROGRAM).symlink_to(sys.executable)
    assert project_python(tmp_path, tmp_path, "pytest") == f".venv/{PROGRAM}"


def _after(output: str | None, label: str) -> str:
    return (output or "").split(label, 1)[1].splitlines()[0]


def _same_folder(one: str, other: Path) -> bool:
    return os.path.samefile(one, other)


class _Seen(LocalSandbox):
    """Notes the commands instead of running them."""

    def __init__(self, workspace: Path) -> None:
        super().__init__(workspace)
        self.commands: list[str] = []

    async def run(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> ExecResult:
        self.commands.append(command)
        return ExecResult(0, "1 passed", "")


async def _run_tests(
    workspace: Path, args: dict[str, str], sandbox: _Seen
) -> tuple[list[str], str]:
    shown: list[str] = []

    async def approve(request: ApprovalRequest) -> ApprovalDecision:
        shown.append(request.summary)
        return ApprovalDecision.approve()

    ctx = ToolContext(
        workspace_dir=str(workspace),
        sandbox=sandbox,
        approval_mode=ApprovalMode.AUTO,
        permission_policy={"code_execution": "ask"},
        approve=approve,
    )
    result = await RunTestsTool().execute(args, ctx)
    assert result.ok, result.error
    return shown, result.output or ""


@pytest.mark.parametrize(
    ("args", "rest"),
    [
        ({}, "-m pytest -q"),
        ({"command": "pytest"}, "-m pytest -q"),
        (
            {"command": "pytest tests/test_a.py -k one"},
            "-m pytest tests/test_a.py -k one",
        ),
        ({"command": "python -m pytest tests"}, "-m pytest tests"),
        ({"command": "python run_tests.py"}, "run_tests.py"),
    ],
)
async def test_run_tests_asks_about_and_runs_the_same_command(
    tmp_path: Path, args: dict[str, str], rest: str
) -> None:
    _environment(tmp_path, "pytest")
    (tmp_path / "tests").mkdir()
    sandbox = _Seen(tmp_path)
    shown, output = await _run_tests(tmp_path, args, sandbox)
    expected = f".venv/{PROGRAM} {rest}"
    assert sandbox.commands == [expected]
    assert set(shown) == {expected}
    assert f"(ran {expected})" in output


@pytest.mark.parametrize(
    "command", ["python -m pytest && echo done", "npm test", "python -m unittest"]
)
async def test_any_other_command_runs_as_it_was_given(
    tmp_path: Path, command: str
) -> None:
    _environment(tmp_path, "pytest")
    sandbox = _Seen(tmp_path)
    await _run_tests(tmp_path, {"command": command}, sandbox)
    assert sandbox.commands == [command]


@pytest.mark.parametrize(
    "shell", [host_shell(), *([POWERSHELL] if WINDOWS else [])], ids=lambda s: s.kind
)
async def test_a_real_environment_runs_in_every_shell(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shell: Shell
) -> None:
    monkeypatch.setattr(local_sandbox_module, "host_shell", lambda: shell)
    venv.create(tmp_path / ".venv", with_pip=False, symlinks=not WINDOWS)
    (tmp_path / "run_tests.py").write_text(
        "import sys; print('prefix', sys.prefix)\n", encoding="utf-8"
    )
    ctx = ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.AUTO,
    )
    result = await RunTestsTool().execute({"command": "python run_tests.py"}, ctx)
    assert result.ok, result.error
    assert _same_folder(_after(result.output, "prefix "), tmp_path / ".venv")


def test_a_rule_for_python_covers_the_projects_own(tmp_path: Path) -> None:
    command = f".venv/{PROGRAM} -m pytest -q"
    assert command_allowlisted(command, ["python -m pytest"], workspace=tmp_path)
    assert looks_like_test_command(command)
    assert not looks_like_test_command(f"evil/{PROGRAM} -m pytest")


def test_checks_use_the_environment_of_their_own_folder(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    (backend / "tests").mkdir(parents=True)
    (backend / "pyproject.toml").write_text(
        "[tool.ruff]\n[tool.pytest.ini_options]\n", encoding="utf-8"
    )
    _environment(backend, "pytest")
    checks = detect_checks(tmp_path, None, ["backend/a.py"], own_python=True)
    assert [(check.folder, check.command) for check in checks] == [
        ("backend", "python -m ruff check ."),
        ("backend", f".venv/{PROGRAM} -m pytest -q"),
    ]
    # In a container this computer's environment is of no use.
    plain = detect_checks(tmp_path, None, ["backend/a.py"])
    assert [check.command for check in plain] == [
        "python -m ruff check .",
        "python -m pytest -q",
    ]


async def test_verification_runs_and_reports_the_projects_python(
    tmp_path: Path,
) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\n", encoding="utf-8"
    )
    _environment(tmp_path, "pytest")
    sandbox = _Seen(tmp_path)
    asked: list[str] = []

    async def approve(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(request.detail)
        return ApprovalDecision.approve()

    run = CodingRun(
        AgentLoop(MockLLMClient(), ToolRegistry(), "", flags=HarnessFlags())
    )
    run.configure_verification(
        VerifySetup(
            sandbox=sandbox,
            workspace=str(tmp_path),
            decision="ask",
            rounds=1,
            overrides=None,
        ),
        approve=approve,
    )
    run.note_file_change("a.py")
    results = await run.verification(1)
    expected = f".venv/{PROGRAM} -m pytest -q"
    assert results is not None
    assert [result.check.command for result in results] == [expected]
    assert asked == [expected]
    assert sandbox.commands == [expected]
