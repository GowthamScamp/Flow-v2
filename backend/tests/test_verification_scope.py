"""Checks come from the project a change is in, and what already failed is labelled."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.agent.coding_run import CodingRun, VerifySetup
from app.agent.flags import HarnessFlags
from app.agent.verify import (
    Check,
    CheckResult,
    compared_with,
    detect_checks,
    failure_names,
    feedback_message,
)
from app.llm.mock_client import MockLLMClient
from app.sandbox.base import ExecResult
from app.sandbox.local_sandbox import LocalSandbox
from app.tools.registry import ToolRegistry


def _monorepo(root: Path) -> None:
    (root / "frontend" / "src").mkdir(parents=True)
    (root / "frontend" / "package.json").write_text(
        json.dumps({"scripts": {"test": "vitest"}}), encoding="utf-8"
    )
    (root / "backend" / "app" / "deep").mkdir(parents=True)
    (root / "backend" / "tests").mkdir()
    (root / "backend" / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\n", encoding="utf-8"
    )
    (root / "docs").mkdir()


def test_a_repository_with_nothing_at_its_root_has_no_root_checks(
    tmp_path: Path,
) -> None:
    _monorepo(tmp_path)
    assert detect_checks(tmp_path) == []


def test_a_change_is_checked_by_the_project_above_it(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    checks = detect_checks(tmp_path, None, ["backend/app/deep/a.py"])
    assert [(check.folder, check.command) for check in checks] == [
        ("backend", "python -m pytest -q")
    ]
    assert checks[0].name == "backend: pytest"


def test_changes_in_two_projects_run_both(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    checks = detect_checks(tmp_path, None, ["backend/a.py", "frontend/src/b.ts"])
    assert {check.folder for check in checks} == {"backend", "frontend"}


def test_a_file_outside_every_project_falls_back_to_the_workspace(
    tmp_path: Path,
) -> None:
    _monorepo(tmp_path)
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    checks = detect_checks(tmp_path, None, ["docs/notes.md"])
    assert [(check.folder, check.name) for check in checks] == [("", "ruff")]


def test_the_users_own_list_wins(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    checks = detect_checks(tmp_path, ["make verify"], ["backend/a.py"])
    assert [(check.folder, check.command) for check in checks] == [("", "make verify")]


def test_a_path_leaving_the_workspace_counts_for_nothing(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    assert detect_checks(tmp_path, None, ["../elsewhere/a.py"]) == []


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ("FAILED tests/test_a.py::test_x - assert 1", {"tests/test_a.py::test_x"}),
        (" FAIL  src/a.test.ts > adds", {"src/a.test.ts > adds"}),
        ("src/a.ts(3,5): error TS2322: nope", {"src/a.ts TS2322"}),
        ("app/a.py:3:1: F401 unused", {"app/a.py F401 unused"}),
        ("app/a.py:3: error: bad type", {"app/a.py bad type"}),
        ("--- FAIL: TestAdd (0.00s)", {"TestAdd"}),
        ("test tests::adds ... FAILED", {"tests::adds"}),
        ("nothing to see", set()),
    ],
)
def test_failures_are_named_without_their_line_numbers(
    output: str, expected: set[str]
) -> None:
    assert failure_names(output) == expected


def _result(output: str, *, ok: bool = False) -> CheckResult:
    return CheckResult(Check("t", "t"), ok, 0 if ok else 1, False, output)


def test_the_same_failures_as_before_are_not_the_agents() -> None:
    labelled = compared_with(
        _result("app/a.py:9:1: F401 unused"), _result("app/a.py:3:1: F401 unused")
    )
    assert labelled.pre_existing
    assert not labelled.needs_fixing


def test_a_new_failure_is_the_agents_and_old_ones_are_named() -> None:
    labelled = compared_with(
        _result("FAILED a.py::old\nFAILED a.py::new"), _result("FAILED a.py::old")
    )
    assert not labelled.pre_existing
    assert labelled.needs_fixing
    assert labelled.old_failures == ("a.py::old",)


def test_a_check_that_passed_before_is_the_agents() -> None:
    labelled = compared_with(_result("FAILED a.py::x"), _result("", ok=True))
    assert labelled.needs_fixing


def test_with_nothing_to_compare_it_is_the_agents() -> None:
    assert compared_with(_result("FAILED a.py::x"), None).needs_fixing


def test_unreadable_output_compares_as_a_whole_ignoring_numbers() -> None:
    same = compared_with(_result("boom after 12.5s"), _result("boom after 3s"))
    other = compared_with(_result("boom after 12.5s"), _result("different"))
    assert same.pre_existing
    assert other.needs_fixing


def test_the_model_is_told_what_is_not_its_to_fix() -> None:
    new = CheckResult(
        Check("pytest", "pytest"),
        False,
        1,
        False,
        "FAILED a.py::old\nFAILED a.py::new",
        old_failures=("a.py::old",),
    )
    old = CheckResult(Check("ruff", "ruff ."), False, 1, False, "x", pre_existing=True)
    message = feedback_message([new, old], 1, 2)

    assert "## pytest" in message
    assert "## ruff" not in message
    assert "not yours to fix unless asked: a.py::old" in message
    assert "leave them unless asked: ruff" in message


class _Scripted(LocalSandbox):
    """Reports whatever the test says, and records what it was asked to run."""

    def __init__(self, root: Path, outputs: list[ExecResult]) -> None:
        super().__init__(root)
        self.outputs = outputs
        self.commands: list[str] = []

    async def run(self, command: str, *, timeout_s: int = 60, network: bool = False):
        self.commands.append(command)
        return self.outputs.pop(0)


def _run(tmp_path: Path, sandbox: _Scripted, *, decision: str = "allow") -> CodingRun:
    from app.agent.loop import AgentLoop

    run = CodingRun(
        AgentLoop(MockLLMClient(), ToolRegistry(), "", flags=HarnessFlags())
    )
    run.configure_verification(
        VerifySetup(
            sandbox=sandbox,
            workspace=str(tmp_path),
            decision=decision,
            rounds=2,
            overrides=None,
        )
    )
    return run


FAILED = ExecResult(exit_code=1, stdout="FAILED a.py::old", stderr="", timed_out=False)
PASSED = ExecResult(exit_code=0, stdout="ok", stderr="", timed_out=False)


@pytest.mark.asyncio
async def test_the_first_change_notes_how_things_stood(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    sandbox = _Scripted(tmp_path, [FAILED, FAILED])
    run = _run(tmp_path, sandbox)

    await run.before_change("backend/a.py")
    await run.before_change("backend/b.py")  # same project: not run again
    assert len(sandbox.commands) == 1
    assert "backend" in sandbox.commands[0]

    run.note_file_change("backend/a.py")
    results = await run.verification(1)
    assert results is not None
    assert results[0].pre_existing


@pytest.mark.asyncio
async def test_what_passed_before_and_fails_now_needs_fixing(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    sandbox = _Scripted(tmp_path, [PASSED, FAILED])
    run = _run(tmp_path, sandbox)

    await run.before_change("backend/a.py")
    run.note_file_change("backend/a.py")
    results = await run.verification(1)

    assert results is not None
    assert results[0].needs_fixing


@pytest.mark.asyncio
async def test_a_command_does_not_run_the_checks_first(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    sandbox = _Scripted(tmp_path, [])
    run = _run(tmp_path, sandbox)

    await run.before_change(None)

    assert sandbox.commands == []


@pytest.mark.asyncio
async def test_the_time_limit_is_for_all_the_checks_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "pyproject.toml").write_text(
        "[tool.ruff]\n[tool.mypy]\n", encoding="utf-8"
    )
    sandbox = _Scripted(tmp_path, [PASSED, PASSED])
    monkeypatch.setattr("app.agent.coding_run.BASELINE_TIMEOUT_S", 0)
    run = _run(tmp_path, sandbox)

    await run.before_change("a.py")

    assert sandbox.commands == []


@pytest.mark.asyncio
async def test_nothing_runs_first_where_it_would_have_to_ask(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    sandbox = _Scripted(tmp_path, [])
    run = _run(tmp_path, sandbox, decision="ask")

    await run.before_change("backend/a.py")

    assert sandbox.commands == []


@pytest.mark.asyncio
async def test_a_denied_mode_runs_nothing_first(tmp_path: Path) -> None:
    _monorepo(tmp_path)
    sandbox = _Scripted(tmp_path, [])
    run = _run(tmp_path, sandbox, decision="deny")

    await run.before_change("backend/a.py")

    assert sandbox.commands == []
