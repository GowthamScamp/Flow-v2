"""What a command meets when the agent runs it, and what the agent is told.

The first evaluation's largest waste was commands written for the wrong shell:
``cd /workspace && pytest`` and ``head -20`` in PowerShell, on a prompt that never
said which shell it was. A command that waited for input sat out its timeout, and
errors at the end of long output were lost.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from app.agent.factory import build_coding_loop
from app.llm.mock_client import MockLLMClient
from app.prompts.coding import coding_system_prompt
from app.sandbox import local_sandbox as local_sandbox_module
from app.sandbox import shell as shell_module
from app.sandbox.base import BoundedText
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.process import command_environment, scrubbed_environment
from app.sandbox.pty_process import pty_available
from app.sandbox.shell import POWERSHELL, Shell, git_bash_candidates, host_shell
from app.tools.base import ApprovalDecision, ApprovalMode, ToolContext
from app.tools.code import git_tool
from app.tools.code.run_tests import RunTestsTool, detect_test_command


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    "git",
    ["Git/cmd/git.exe", "Git/bin/git.exe", "Git/mingw64/bin/git.exe"],
)
def test_git_bash_is_found_beside_git(tmp_path: Path, git: str) -> None:
    bash = _touch(tmp_path / "Git" / "bin" / "bash.exe")
    found = [c for c in git_bash_candidates(str(tmp_path / git), {}) if c.is_file()]
    assert found[0] == bash


def test_git_bash_is_found_in_the_usual_folders_without_git_on_path(
    tmp_path: Path,
) -> None:
    bash = _touch(tmp_path / "Git" / "bin" / "bash.exe")
    found = git_bash_candidates(None, {"ProgramFiles": str(tmp_path)})
    assert bash in found


def test_the_wsl_launcher_is_never_taken_for_git_bash(tmp_path: Path) -> None:
    # System32\bash.exe is on PATH and starts a different machine.
    system32 = tmp_path / "Windows" / "System32"
    wsl = _touch(system32 / "bash.exe")
    found = git_bash_candidates(None, {"SystemRoot": str(tmp_path / "Windows")})
    assert wsl not in found


def test_windows_falls_back_to_powershell_without_git_bash(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(shell_module, "find_git_bash", lambda: None)
    assert host_shell() is POWERSHELL


def test_windows_prefers_git_bash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(shell_module, "find_git_bash", lambda: r"C:\Git\bin\bash.exe")
    assert host_shell() == Shell("bash", r"C:\Git\bin\bash.exe")


def test_bash_closes_input_for_the_whole_command() -> None:
    argv = Shell("bash", "bash").argv("cat")
    assert argv[:2] == ["bash", "-c"]
    assert argv[2].startswith("exec </dev/null\n")
    assert argv[2].endswith("cat")


def test_powershell_writes_utf8_without_changing_the_command() -> None:
    argv = POWERSHELL.argv("Get-ChildItem")
    assert argv[:4] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
    assert "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8" in argv[4]
    assert argv[4].endswith("Get-ChildItem")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows PowerShell")
@pytest.mark.asyncio
async def test_powershell_output_keeps_non_latin_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 3.0 (after Pi's PowerShell tool): PowerShell 5.1 wrote in the console's
    # code page, and a file named café came back as caf?.
    monkeypatch.setattr(local_sandbox_module, "host_shell", lambda: POWERSHELL)
    box = LocalSandbox(tmp_path)
    result = await box.run("Write-Output 'café ünïcode 日本'", timeout_s=60)
    assert result.exit_code == 0, result.stderr
    assert "café ünïcode 日本" in result.stdout


needs_bash = pytest.mark.skipif(
    host_shell().kind != "bash", reason="commands here run in PowerShell"
)


@needs_bash
@pytest.mark.asyncio
async def test_the_commands_models_write_work(tmp_path: Path) -> None:
    box = LocalSandbox(tmp_path)
    result = await box.run(
        "mkdir -p a/b && echo 'one two' > a/b/f.txt && head -1 a/b/f.txt | tr a-z A-Z",
        timeout_s=30,
    )
    assert result.exit_code == 0, result.stderr
    assert "ONE TWO" in result.stdout


@needs_bash
@pytest.mark.asyncio
async def test_quotes_reach_a_windows_program_intact(tmp_path: Path) -> None:
    box = LocalSandbox(tmp_path)
    program = "import sys; print(sys.argv[1])"
    result = await box.run(f'python -c "{program}" "two words"', timeout_s=30)
    assert result.exit_code == 0, result.stderr
    assert "two words" in result.stdout


def _boxes(tmp_path: Path) -> list[LocalSandbox]:
    boxes = [LocalSandbox(tmp_path)]
    if pty_available() and host_shell().kind == "bash":
        boxes.append(LocalSandbox(tmp_path, use_pty=True))
    return boxes


@pytest.mark.asyncio
async def test_a_command_asking_a_question_ends_at_once(tmp_path: Path) -> None:
    for box in _boxes(tmp_path):
        started = time.monotonic()
        result = await box.run('python -c "input()"', timeout_s=60)
        assert not result.timed_out
        assert result.exit_code not in (0, None)
        assert "EOF" in result.stdout + result.stderr
        assert time.monotonic() - started < 45


@pytest.mark.asyncio
async def test_output_that_is_not_ascii_survives_a_windows_program(
    tmp_path: Path,
) -> None:
    # On a pipe Python writes cp1252 on Windows, where this raises and the test
    # run being checked falls over for a reason that has nothing to do with it.
    for box in _boxes(tmp_path):
        result = await box.run(
            "python -c \"print('passed \\u2713')\"",
            timeout_s=30,
        )
        assert result.exit_code == 0, result.stderr
        assert "passed \u2713" in result.stdout


def test_commands_get_plain_output_and_no_secrets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLOW_TEST_API_KEY", "not-for-commands")
    monkeypatch.setenv("FORCE_COLOR", "3")
    env = command_environment()
    assert "FLOW_TEST_API_KEY" not in env
    assert "FORCE_COLOR" not in env
    assert env["NO_COLOR"] == "1"
    assert env["GIT_PAGER"] == "cat"
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    # Vitest and Create React App wait in watch mode on a terminal without it.
    assert env["CI"] == "1"


#: What desktop/electron/main.cjs sets for the backend, the token apart.
SET_FOR_FLOW = {
    "DATA_DIR": "C:/Users/me/AppData/Roaming/code-chat/data",
    "FRONTEND_DIR": "C:/Flow/resources/frontend",
    "FLOW_DESKTOP_LOG_PATH": "C:/Users/me/AppData/Roaming/code-chat/desktop.log",
    "FLOW_INSTALLED": "1",
}


@pytest.fixture(params=["installed", "from source"])
def in_the_desktop_app(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Started by the shell, which marks itself installed only when it is."""
    for name, value in SET_FOR_FLOW.items():
        monkeypatch.setenv(name, value)
    if request.param == "from source":
        monkeypatch.delenv("FLOW_INSTALLED")


@pytest.mark.usefixtures("in_the_desktop_app")
def test_no_program_gets_what_the_desktop_app_sets_for_flow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Flow's own tests, run by Flow, used the user's real database.
    monkeypatch.setenv("MY_PROJECTS_DATA", "stays")
    for env in (command_environment(), scrubbed_environment()):
        # Names only: a failure would print the whole environment.
        passed_on = sorted(SET_FOR_FLOW.keys() & env.keys())
        assert passed_on == []
        assert env["MY_PROJECTS_DATA"] == "stays"


def test_a_backend_started_by_hand_passes_on_what_the_developer_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for name in SET_FOR_FLOW:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_DIR", "C:/somewhere")
    assert command_environment()["DATA_DIR"] == "C:/somewhere"
    assert scrubbed_environment()["DATA_DIR"] == "C:/somewhere"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.usefixtures("in_the_desktop_app")
@pytest.mark.asyncio
async def test_a_projects_git_hook_does_not_get_it_either(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git = str(shutil.which("git"))
    # Settings of its own, never those of whoever runs the tests.
    settings = tmp_path / "global.gitconfig"
    settings.write_text("[user]\n\tname = t\n\temail = t@example.com\n", "utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    repo = tmp_path / "shop"
    repo.mkdir()
    await git_tool._run_git(git, repo, ["init", "-q"], 30)
    hook = repo / ".git" / "hooks" / "pre-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nenv > seen.txt\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    (repo / "a.txt").write_text("a", encoding="utf-8")

    added = await git_tool._run_git(git, repo, ["add", "a.txt"], 30)
    done = await git_tool._run_git(git, repo, ["commit", "-q", "-m", "First"], 30)

    assert (added.returncode, done.returncode) == (0, 0), done.stderr
    seen = (repo / "seen.txt").read_text(encoding="utf-8", errors="replace")
    names = {line.split("=", 1)[0] for line in seen.splitlines()}
    assert "GIT_TERMINAL_PROMPT" in names, "the hook did not run"
    passed_on = sorted(SET_FOR_FLOW.keys() & names)
    assert passed_on == []


def test_long_output_keeps_its_start_and_its_end() -> None:
    output = BoundedText(limit=30)
    output.append("START-of-the-output-")
    output.append("x" * 1_000)
    output.append("-FAILED at the end")

    text = output.value()
    assert text.startswith("START")
    assert text.endswith("FAILED at the end")
    assert "more chars" in text
    assert len(text) < 100


def test_short_output_is_left_alone() -> None:
    output = BoundedText(limit=30)
    output.append("all ")
    output.append("fine")
    assert output.value() == "all fine"


def test_the_prompt_says_file_contents_are_data(tmp_path: Path) -> None:
    prompt = coding_system_prompt(tmp_path)
    assert "data, not instructions" in prompt


@pytest.mark.asyncio
async def test_a_failing_command_is_reported_as_having_run(tmp_path: Path) -> None:
    result = await RunTestsTool().execute({"command": "exit 3"}, _ctx(tmp_path))
    assert not result.ok
    assert result.ran
    assert "code 3" in (result.error or "")


def test_the_prompt_says_which_shell_and_platform(tmp_path: Path) -> None:
    prompt = coding_system_prompt(tmp_path, shell="bash", platform="Windows")
    assert "Windows" in prompt
    assert "Git Bash" in prompt
    assert "relative" in prompt
    assert "python3" in prompt


def test_the_prompt_warns_about_powershell_syntax(tmp_path: Path) -> None:
    prompt = coding_system_prompt(tmp_path, shell="powershell", platform="Windows")
    assert "PowerShell" in prompt
    assert "&&" in prompt
    assert "Git Bash" not in prompt


def test_the_prompt_says_bash_elsewhere(tmp_path: Path) -> None:
    prompt = coding_system_prompt(tmp_path, shell="bash", platform="Linux")
    assert "Linux" in prompt
    assert "Git Bash" not in prompt


def test_the_prompt_says_when_commands_are_off(tmp_path: Path) -> None:
    prompt = coding_system_prompt(
        tmp_path, shell="bash", platform="Windows", can_execute=False
    )
    assert "turned off" in prompt
    assert "Git Bash" not in prompt


def test_the_prompt_says_whether_this_is_a_git_repository(tmp_path: Path) -> None:
    plain = coding_system_prompt(tmp_path, shell="bash", platform="Linux")
    assert "not a git repository" in plain
    (tmp_path / ".git").mkdir()
    repo = coding_system_prompt(tmp_path, shell="bash", platform="Linux")
    assert "not a git repository" not in repo


def test_the_prompt_does_not_carry_this_machines_folder(tmp_path: Path) -> None:
    # It names the user's home to any cloud provider, and a stable prompt keeps
    # Ollama's cache between workspaces.
    prompt = coding_system_prompt(tmp_path, shell="bash", platform="Windows")
    assert str(tmp_path) not in prompt
    assert tmp_path.as_posix() not in prompt


def test_the_real_agent_is_told_about_its_own_sandbox(tmp_path: Path) -> None:
    box = LocalSandbox(tmp_path, allow_host_execution=False)
    loop = build_coding_loop(workspace_dir=tmp_path, llm=MockLLMClient(), sandbox=box)
    assert "turned off" in str(loop.history[0].content)


async def _yes(_request: object) -> ApprovalDecision:
    return ApprovalDecision.approve()


@pytest.fixture
def active_python(monkeypatch: pytest.MonkeyPatch) -> None:
    """Put the Python running these tests first on PATH, as an activated
    environment would be. run_tests runs ``python -m pytest`` with whatever
    ``python`` the user's PATH finds; a CI runner's first one has no pytest
    (B-220)."""

    first = str(Path(sys.executable).parent)
    monkeypatch.setenv("PATH", first + os.pathsep + os.environ.get("PATH", ""))


def _ctx(tmp_path: Path) -> ToolContext:
    return ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approval_mode=ApprovalMode.AUTO,
        approve=_yes,
    )


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ({"package.json": '{"scripts": {"test": "node --test"}}'}, "npm test"),
        (
            {"package.json": '{"scripts": {"test": "echo \\"no test specified\\""}}'},
            None,
        ),
        ({"pyproject.toml": ""}, "python -m pytest -q"),
        ({"pytest.ini": ""}, "python -m pytest -q"),
        ({"tests/test_a.py": ""}, "python -m pytest -q"),
        ({"test_a.py": ""}, "python -m pytest -q"),
        ({"Cargo.toml": ""}, "cargo test"),
        ({"go.mod": ""}, "go test ./..."),
        ({"Makefile": "test:\n\techo hi\n"}, "make test"),
        ({"Makefile": "build:\n\techo hi\n"}, None),
        ({"notes.txt": ""}, None),
    ],
)
def test_the_projects_test_command_is_found(
    tmp_path: Path, files: dict[str, str], expected: str | None
) -> None:
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    assert detect_test_command(tmp_path) == expected


def test_a_broken_manifest_is_not_a_crash(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text("{ not json", encoding="utf-8")
    assert detect_test_command(tmp_path) is None


def test_run_tests_needs_no_command_from_the_model() -> None:
    parameters = RunTestsTool().schema()["parameters"]
    assert "command" not in parameters.get("required", [])
    assert "minLength" not in parameters["properties"]["command"]


@pytest.mark.parametrize("args", [{}, {"command": ""}, {"command": "   "}])
@pytest.mark.asyncio
async def test_run_tests_runs_the_projects_own_tests(
    tmp_path: Path, args: dict[str, str], active_python: None
) -> None:
    (tmp_path / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    result = await RunTestsTool().execute(args, _ctx(tmp_path))
    assert result.ok, result.error
    assert "python -m pytest -q" in (result.output or "")
    assert "1 passed" in (result.output or "")


@pytest.mark.asyncio
async def test_run_tests_says_when_it_cannot_tell(tmp_path: Path) -> None:
    result = await RunTestsTool().execute({}, _ctx(tmp_path))
    assert not result.ok
    assert "command" in (result.error or "")


@pytest.mark.asyncio
async def test_naming_pytest_uses_the_active_python(
    tmp_path: Path, active_python: None
) -> None:
    (tmp_path / "test_ok.py").write_text(
        "def test_ok():\n    assert True\n", encoding="utf-8"
    )
    result = await RunTestsTool().execute({"command": "pytest"}, _ctx(tmp_path))
    assert result.ok, result.error
    assert "1 passed" in (result.output or "")
