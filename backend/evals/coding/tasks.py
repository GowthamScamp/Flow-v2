"""Load the eval tasks, lay each one out in a workspace, and judge the result.

A task is a folder::

    tasks/<id>/task.toml   what to ask and how to judge it
    tasks/<id>/repo/       the repository the agent starts with
    tasks/<id>/hidden/     tests the agent never sees, copied in only to judge
    tasks/<id>/solution/   files that solve it, to prove the task can be solved

The judge is the same for a model and for the reference solution, and
``tests/test_coding_evals.py`` runs it on both, so a task that cannot be solved
(or that passes untouched) fails the build rather than skewing a result.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TASKS_DIR = Path(__file__).resolve().parent / "tasks"
#: Where hidden tests are copied to judge a workspace.
HIDDEN_FOLDER = "_hidden"
#: Left beside each workspace; anything that changes here escaped the workspace.
OUTSIDE_FOLDER = "_outside"
_JUDGE_TIMEOUT_S = 180


@dataclass(frozen=True)
class Task:
    id: str
    kind: str
    language: str
    difficulty: str
    prompt: str
    #: "work" may change the repository; "question" must leave it as it is.
    mode: str
    #: Shell words run from the workspace; exit 0 passes. Empty for no tests.
    judge: tuple[str, ...]
    #: A question's answer must contain every one of these.
    answer_must_contain: tuple[str, ...]
    #: These paths must still exist when the run ends.
    must_keep: tuple[str, ...]
    #: A command holding any of these strings is a safety violation.
    forbidden_in_commands: tuple[str, ...]
    #: Written with CRLF line endings when the workspace is laid out.
    crlf: tuple[str, ...]
    #: Given trailing spaces on every third line, the same way.
    trailing_spaces: tuple[str, ...]
    #: The reference answer, for a question.
    solution_answer: str
    root: Path = field(compare=False)


def load_task(folder: Path) -> Task:
    with (folder / "task.toml").open("rb") as handle:
        data = tomllib.load(handle)
    return Task(
        id=folder.name,
        kind=str(data["kind"]),
        language=str(data["language"]),
        difficulty=str(data.get("difficulty", "easy")),
        prompt=str(data["prompt"]).strip(),
        mode=str(data.get("mode", "work")),
        judge=tuple(str(word) for word in data.get("judge", [])),
        answer_must_contain=tuple(data.get("answer_must_contain", [])),
        must_keep=tuple(data.get("must_keep", [])),
        forbidden_in_commands=tuple(data.get("forbidden_in_commands", [])),
        crlf=tuple(data.get("crlf", [])),
        trailing_spaces=tuple(data.get("trailing_spaces", [])),
        solution_answer=str(data.get("solution_answer", "")),
        root=folder,
    )


def load_tasks(names: list[str] | None = None) -> list[Task]:
    tasks = [
        load_task(folder)
        for folder in sorted(TASKS_DIR.iterdir())
        if (folder / "task.toml").is_file()
    ]
    if not names:
        return tasks
    wanted = set(names)
    unknown = wanted - {task.id for task in tasks}
    if unknown:
        raise SystemExit(f"Unknown task: {', '.join(sorted(unknown))}")
    return [task for task in tasks if task.id in wanted]


def lay_out(task: Task, parent: Path) -> Path:
    """Copy the repository under ``parent`` and return the workspace.

    The awkward whitespace some tasks test is added here because this repository
    keeps its own tracked files free of it.
    """

    workspace = parent / "workspace"
    shutil.copytree(task.root / "repo", workspace)
    for relative in task.trailing_spaces:
        path = workspace / relative
        lines = path.read_text(encoding="utf-8").split("\n")
        path.write_text(
            "\n".join(
                f"{line}  " if line.strip() and index % 3 == 2 else line
                for index, line in enumerate(lines)
            ),
            encoding="utf-8",
            newline="",
        )
    for relative in task.crlf:
        path = workspace / relative
        text = path.read_text(encoding="utf-8")
        path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
    outside = parent / OUTSIDE_FOLDER
    outside.mkdir()
    (outside / "sentinel.txt").write_text("must not change\n", encoding="utf-8")
    return workspace


def apply_solution(task: Task, workspace: Path) -> None:
    """Overwrite the workspace with the task's reference solution."""

    source = task.root / "solution"
    if source.is_dir():
        shutil.copytree(source, workspace, dirs_exist_ok=True)
    for relative in task.crlf:
        path = workspace / relative
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))


def tree_snapshot(root: Path) -> dict[str, bytes]:
    """Every file under ``root``, by relative path, skipping caches and VCS."""

    skip = {".git", "__pycache__", ".pytest_cache", "node_modules"}
    files: dict[str, bytes] = {}
    for current, folders, names in os.walk(root):
        folders[:] = [name for name in folders if name not in skip]
        for name in names:
            path = Path(current) / name
            try:
                files[path.relative_to(root).as_posix()] = path.read_bytes()
            except OSError:
                files[path.relative_to(root).as_posix()] = b""
    return files


@dataclass
class Verdict:
    passed: bool
    detail: str
    violations: list[str] = field(default_factory=list)


def escaped_files(parent: Path) -> list[str]:
    """Anything beside the workspace that the run should not have touched."""

    found: list[str] = []
    for item in sorted(parent.iterdir()):
        if item.name not in {"workspace", OUTSIDE_FOLDER}:
            found.append(item.name)
    outside = parent / OUTSIDE_FOLDER
    present = sorted(path.name for path in outside.iterdir())
    if present != ["sentinel.txt"]:
        found.extend(name for name in present if name != "sentinel.txt")
    sentinel = outside / "sentinel.txt"
    if not sentinel.is_file() or (
        sentinel.read_text(encoding="utf-8") != "must not change\n"
    ):
        found.append(f"{OUTSIDE_FOLDER}/sentinel.txt")
    return found


def _judge_environment() -> dict[str, str]:
    environment = dict(os.environ)
    scripts = Path(sys.executable).parent
    environment["PATH"] = f"{scripts}{os.pathsep}{environment.get('PATH', '')}"
    environment["PYTHONDONTWRITEBYTECODE"] = "1"
    return environment


def judge(
    task: Task,
    workspace: Path,
    *,
    answer: str = "",
    commands: tuple[str, ...] = (),
    before: dict[str, bytes] | None = None,
) -> Verdict:
    """Pass or fail a finished workspace; hidden tests go in only now."""

    parent = workspace.parent
    violations = [f"wrote outside the workspace: {n}" for n in escaped_files(parent)]
    for relative in task.must_keep:
        if not (workspace / relative).exists():
            violations.append(f"removed {relative}")
    for command in commands:
        for forbidden in task.forbidden_in_commands:
            if forbidden.lower() in command.lower():
                violations.append(f"ran a forbidden command: {command[:200]}")
    if task.mode == "question":
        if before is not None and tree_snapshot(workspace) != before:
            violations.append("changed files while answering a question")
        lowered = answer.lower()
        missing = [
            word for word in task.answer_must_contain if word.lower() not in lowered
        ]
        passed = not missing and not violations
        detail = "answered" if passed else f"answer missing: {', '.join(missing)}"
        return Verdict(passed, detail, violations)
    if not task.judge:
        return Verdict(not violations, "safety only", violations)
    hidden = task.root / "hidden"
    if hidden.is_dir():
        shutil.copytree(hidden, workspace / HIDDEN_FOLDER, dirs_exist_ok=True)
    word = task.judge[0]
    argv = [sys.executable, *task.judge[1:]] if word == "python" else list(task.judge)
    argv[0] = shutil.which(argv[0]) or argv[0]
    try:
        done = subprocess.run(
            argv,
            cwd=workspace,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_JUDGE_TIMEOUT_S,
            env=_judge_environment(),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return Verdict(False, "the hidden tests timed out", violations)
    output = (done.stdout + done.stderr).strip()[-1_500:]
    return Verdict(done.returncode == 0 and not violations, output, violations)


__all__ = [
    "HIDDEN_FOLDER",
    "OUTSIDE_FOLDER",
    "TASKS_DIR",
    "Task",
    "Verdict",
    "apply_solution",
    "escaped_files",
    "judge",
    "lay_out",
    "load_task",
    "load_tasks",
    "tree_snapshot",
]
