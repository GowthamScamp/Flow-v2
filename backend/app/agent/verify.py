"""Automatic verification: run a project's own checks after the agent edits it.

The checks are the ones the project already declares — package.json scripts,
pytest/ruff/mypy configured in pyproject.toml, Makefile targets, cargo and go
test — or a per-workspace list the user sets. They run in the workspace's
sandbox under the same execution rules as any command, and their failures go
back to the model as the next message so it can fix what it broke.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from ..sandbox.base import Sandbox
from .cancel import CancelToken, until_cancelled

#: Seconds one check may run.
CHECK_TIMEOUT_S = 300
#: Output kept from a failing check, from its end (where errors usually are).
_TAIL_CHARS = 6_000
_MAX_CHECKS = 6


@dataclass(frozen=True)
class Check:
    name: str
    command: str


@dataclass(frozen=True)
class CheckResult:
    check: Check
    ok: bool
    exit_code: int | None
    timed_out: bool
    output: str

    def wire(self) -> dict[str, object]:
        return {
            "name": self.check.name,
            "command": self.check.command,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "output": "" if self.ok else self.output,
        }


def _package_checks(root: Path) -> list[Check]:
    manifest = root / "package.json"
    try:
        scripts = json.loads(manifest.read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(scripts, dict):
        return []
    checks: list[Check] = []
    for script in ("typecheck", "type-check", "lint"):
        if isinstance(scripts.get(script), str):
            checks.append(Check(script, f"npm run {script}"))
            break
    if isinstance(scripts.get("lint"), str) and not any(
        c.name == "lint" for c in checks
    ):
        checks.append(Check("lint", "npm run lint"))
    test = scripts.get("test")
    if isinstance(test, str) and "no test specified" not in test:
        checks.append(Check("test", "npm test"))
    return checks


def _python_checks(root: Path) -> list[Check]:
    pyproject = root / "pyproject.toml"
    tool: dict[str, object] = {}
    if pyproject.is_file():
        try:
            parsed = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            parsed = {}
        raw_tool = parsed.get("tool")
        tool = raw_tool if isinstance(raw_tool, dict) else {}
    checks: list[Check] = []
    if "ruff" in tool:
        checks.append(Check("ruff", "python -m ruff check ."))
    if "mypy" in tool:
        checks.append(Check("mypy", "python -m mypy"))
    has_tests = (root / "tests").is_dir() or (root / "test").is_dir()
    if "pytest" in tool or (
        has_tests and (pyproject.is_file() or (root / "setup.py").is_file())
    ):
        checks.append(Check("pytest", "python -m pytest -q -x"))
    return checks


def _make_checks(root: Path) -> list[Check]:
    makefile = root / "Makefile"
    try:
        text = makefile.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    targets = set(re.findall(r"^([A-Za-z][\w-]*)\s*:", text, re.MULTILINE))
    return [
        Check(target, f"make {target}")
        for target in ("check", "test")
        if target in targets
    ][:1]


def detect_checks(workspace: Path, overrides: list[str] | None = None) -> list[Check]:
    """The checks this workspace declares, or the user's own list when set."""

    if overrides:
        return [
            Check(command.split()[0] if command.split() else "check", command)
            for command in overrides
            if command.strip()
        ][:_MAX_CHECKS]
    checks = _package_checks(workspace) + _python_checks(workspace)
    if not checks:
        checks = _make_checks(workspace)
    if not checks and (workspace / "Cargo.toml").is_file():
        checks = [Check("cargo test", "cargo test")]
    if not checks and (workspace / "go.mod").is_file():
        checks = [Check("go test", "go test ./...")]
    return checks[:_MAX_CHECKS]


async def run_checks(
    sandbox: Sandbox, checks: list[Check], *, cancel: CancelToken | None = None
) -> list[CheckResult]:
    """Run the checks in order. Stop ends the one running, and none are returned:
    part of a set says nothing about the work."""

    results: list[CheckResult] = []
    for check in checks:
        outcome = await until_cancelled(
            sandbox.run(check.command, timeout_s=CHECK_TIMEOUT_S, network=False),
            cancel,
        )
        if outcome is None:
            return []
        output = "\n".join(part for part in (outcome.stdout, outcome.stderr) if part)
        results.append(
            CheckResult(
                check=check,
                ok=outcome.ok and not outcome.timed_out,
                exit_code=outcome.exit_code,
                timed_out=outcome.timed_out,
                output=output[-_TAIL_CHARS:],
            )
        )
    return results


def feedback_message(results: list[CheckResult], attempt: int, limit: int) -> str:
    """The follow-up the model receives when checks fail after its edits."""

    failed = [result for result in results if not result.ok]
    lines = [
        f"[Automatic verification, round {attempt} of {limit}] The project's checks "
        "ran after your edits and some failed. Fix the causes (not the checks), "
        "then stop; they will run again automatically.",
    ]
    for result in failed:
        reason = "timed out" if result.timed_out else f"exit code {result.exit_code}"
        lines.append(f"\n## {result.check.name} — `{result.check.command}` ({reason})")
        lines.append("```\n" + (result.output.strip() or "(no output)") + "\n```")
    passed = [result.check.name for result in results if result.ok]
    if passed:
        lines.append("\nPassing: " + ", ".join(passed))
    return "\n".join(lines)
