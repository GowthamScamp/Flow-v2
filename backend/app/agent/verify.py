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
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import Path

from ..sandbox.base import Sandbox
from ..tools.code.masking import hide_secret_values
from ..tools.code.project_python import project_python
from .cancel import CancelToken, until_cancelled

#: Seconds one check may run.
CHECK_TIMEOUT_S = 300
#: Output kept from a failing check, from its end (where errors usually are).
_TAIL_CHARS = 6_000
_MAX_CHECKS = 6
#: Seconds all checks get before the agent's first change to a project. It holds up
#: that change, so past this the agent goes without knowing what was already failing.
BASELINE_TIMEOUT_S = 60
#: What marks a folder as a project with its own checks.
_MANIFESTS = (
    "package.json",
    "pyproject.toml",
    "setup.py",
    "Makefile",
    "Cargo.toml",
    "go.mod",
)


@dataclass(frozen=True)
class Check:
    name: str
    command: str
    #: Where it runs, relative to the workspace; "" is the workspace itself.
    folder: str = ""


@dataclass(frozen=True)
class CheckResult:
    check: Check
    ok: bool
    exit_code: int | None
    timed_out: bool
    output: str
    #: It failed the same way before the agent changed anything.
    pre_existing: bool = False
    #: Of its failures, those that were there before the agent changed anything.
    old_failures: tuple[str, ...] = ()

    @property
    def needs_fixing(self) -> bool:
        return not self.ok and not self.pre_existing

    def wire(self) -> dict[str, object]:
        return {
            "name": self.check.name,
            "command": self.check.command,
            "ok": self.ok,
            "exit_code": self.exit_code,
            "timed_out": self.timed_out,
            "output": "" if self.ok else self.output,
            "pre_existing": self.pre_existing,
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


def _python_checks(root: Path, workspace: Path | None) -> list[Check]:
    """``workspace``: use the project's own Python, if it has one in there."""

    def run(module: str, rest: str = "") -> Check:
        python = project_python(root, workspace, module) if workspace else "python"
        return Check(module, f"{python} -m {module}{rest}")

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
        checks.append(run("ruff", " check ."))
    if "mypy" in tool:
        checks.append(run("mypy"))
    has_tests = (root / "tests").is_dir() or (root / "test").is_dir()
    if "pytest" in tool or (
        has_tests and (pyproject.is_file() or (root / "setup.py").is_file())
    ):
        # Not -x: stopping at a failure that was already there would hide a new one.
        checks.append(run("pytest", " -q"))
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


def _folder_checks(folder: Path, workspace: Path | None) -> list[Check]:
    checks = _package_checks(folder) + _python_checks(folder, workspace)
    if not checks:
        checks = _make_checks(folder)
    if not checks and (folder / "Cargo.toml").is_file():
        checks = [Check("cargo test", "cargo test")]
    if not checks and (folder / "go.mod").is_file():
        checks = [Check("go test", "go test ./...")]
    return checks


def _nearest_project(workspace: Path, relative: str) -> str | None:
    """The closest folder at or above this file that declares a project, or None."""

    parts = Path(relative.replace("\\", "/")).parts[:-1]
    if ".." in parts or Path(relative).is_absolute():
        return None
    for depth in range(len(parts), -1, -1):
        folder = workspace.joinpath(*parts[:depth])
        if any((folder / name).is_file() for name in _MANIFESTS):
            return "/".join(parts[:depth])
    return None


def detect_checks(
    workspace: Path,
    overrides: list[str] | None = None,
    changed: Iterable[str] = (),
    *,
    own_python: bool = False,
) -> list[Check]:
    """The checks to run: the user's own list, or those of what actually changed.

    A repository with ``backend/`` and ``frontend/`` declares nothing at its root, and
    used to get no checks at all. Each changed file now counts for the nearest project
    above it, and with no file named, the workspace itself is that project.

    ``own_python`` runs Python's checks with the project's own environment, which only
    commands that run on this computer can use.
    """

    if overrides:
        return [
            Check(command.split()[0] if command.split() else "check", command)
            for command in overrides
            if command.strip()
        ][:_MAX_CHECKS]
    folders: list[str] = []
    for relative in changed:
        folder = _nearest_project(workspace, relative)
        if folder is not None and folder not in folders:
            folders.append(folder)
    if not folders:
        folders = [""]
    checks: list[Check] = []
    for folder in folders:
        for check in _folder_checks(
            workspace / folder if folder else workspace,
            workspace if own_python else None,
        ):
            checks.append(
                replace(check, name=f"{folder}: {check.name}", folder=folder)
                if folder
                else check
            )
    return checks[:_MAX_CHECKS]


def _in_folder(sandbox: Sandbox, check: Check) -> str:
    """The command as this sandbox's shell runs it in the check's folder."""

    if not check.folder:
        return check.command
    quoted = "'" + check.folder.replace("'", "''") + "'"
    if sandbox.shell == "powershell":
        return f"Set-Location -LiteralPath {quoted}; {check.command}"
    posix = "'" + check.folder.replace("'", "'\\''") + "'"
    return f"cd {posix} && {check.command}"


#: What names one failure, in the output of the usual tools. Line numbers are left out:
#: an edit above an old failure moves it without changing it.
_FAILURE_PATTERNS = (
    re.compile(r"^(?:FAILED|ERROR)\s+(\S+)", re.MULTILINE),  # pytest
    re.compile(r"^\s*(?:FAIL|\u00d7|\u2715)\s+(.+?)\s*$", re.MULTILINE),  # vitest, jest
    re.compile(r"^(.+?)\(\d+,\d+\): error (TS\d+)", re.MULTILINE),  # tsc
    re.compile(r"^(\S+?):\d+(?::\d+)?: (?:error: )?(.+)$", re.MULTILINE),  # ruff, mypy
    re.compile(r"^--- FAIL: (\S+)", re.MULTILINE),  # go
    re.compile(r"^test (\S+) \.\.\. FAILED", re.MULTILINE),  # cargo
)
_VARYING = re.compile(r"\d+(?:\.\d+)?")


def failure_names(output: str) -> frozenset[str]:
    """The individual failures a check's output reports, as far as it can be read."""

    names: set[str] = set()
    for pattern in _FAILURE_PATTERNS:
        for match in pattern.finditer(output):
            parts = [part for part in match.groups() if part]
            names.add(" ".join(parts).replace("\\", "/"))
    return frozenset(names)


def _same_output(first: str, second: str) -> bool:
    """Whether two runs said the same, apart from timings and counts."""

    return _VARYING.sub("#", first).strip() == _VARYING.sub("#", second).strip()


def compared_with(result: CheckResult, before: CheckResult | None) -> CheckResult:
    """``result``, labelled with what of it was already so before the agent's edits."""

    if result.ok or before is None or before.ok or before.timed_out:
        return result
    now, earlier = failure_names(result.output), failure_names(before.output)
    if now and earlier:
        old = now & earlier
        return replace(
            result,
            pre_existing=now <= earlier,
            old_failures=tuple(sorted(old)),
        )
    return replace(result, pre_existing=_same_output(result.output, before.output))


async def run_checks(
    sandbox: Sandbox,
    checks: list[Check],
    *,
    cancel: CancelToken | None = None,
    timeout_s: int = CHECK_TIMEOUT_S,
    workspace: str | None = None,
) -> list[CheckResult]:
    """Run the checks in order. Stop ends the one running, and none are returned:
    part of a set says nothing about the work.

    ``workspace``: whose secret files' values are taken out of what they print."""

    results: list[CheckResult] = []
    for check in checks:
        outcome = await until_cancelled(
            sandbox.run(_in_folder(sandbox, check), timeout_s=timeout_s, network=False),
            cancel,
        )
        if outcome is None:
            return []
        output = "\n".join(part for part in (outcome.stdout, outcome.stderr) if part)
        # Before it is cut: half a value would not be known for one.
        output = await hide_secret_values(output, workspace)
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


#: A test still failing may be the very thing the agent was asked to fix.
_IF_ASKED = (
    "If fixing that is what you were asked to do, it is not done yet, so keep going. "
    "If it has nothing to do with your task, leave it alone and finish."
)


#: How the message that sends failing checks back to the model begins. It is stored
#: among the user's messages, so this is also how the transcript tells it apart.
_FEEDBACK_START = "[Automatic verification, round "


def is_feedback(text: str) -> bool:
    """Whether a stored user message is the checks' output, not the user's words."""

    return text.startswith(_FEEDBACK_START)


def feedback_message(results: list[CheckResult], attempt: int, limit: int) -> str:
    """The follow-up the model receives when checks fail after its edits."""

    failed = [result for result in results if result.needs_fixing]
    still = [result for result in results if result.pre_existing]
    lines = [
        f"{_FEEDBACK_START}{attempt} of {limit}] The project's checks "
        "ran after your edits and some failed. Fix the causes (not the checks), "
        "then stop; they will run again automatically."
        if failed
        else f"{_FEEDBACK_START}{attempt} of {limit}] The project's "
        "checks ran after your edits, and nothing new failed.",
    ]
    for result in failed:
        reason = "timed out" if result.timed_out else f"exit code {result.exit_code}"
        lines.append(f"\n## {result.check.name} — `{result.check.command}` ({reason})")
        lines.append("```\n" + (result.output.strip() or "(no output)") + "\n```")
        if result.old_failures:
            lines.append(
                "These were failing before your edits: "
                + ", ".join(result.old_failures[:10])
                + ". "
                + _IF_ASKED
            )
    for result in still:
        reason = "timed out" if result.timed_out else f"exit code {result.exit_code}"
        lines.append(
            f"\n## {result.check.name} — `{result.check.command}` ({reason}), failing "
            f"the same way as before your edits. {_IF_ASKED}"
        )
        lines.append("```\n" + (result.output.strip() or "(no output)") + "\n```")
    passed = [result.check.name for result in results if result.ok]
    if passed:
        lines.append("\nPassing: " + ", ".join(passed))
    return "\n".join(lines)
