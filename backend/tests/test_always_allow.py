"""Always allow a command by its prefix; reject with a word to the agent.

The prefix comes from the command, never from the client or the model, and the
approval is the user's. Whatever is on the list, a destructive or protected command
still asks.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.sandbox.local_sandbox import LocalSandbox
from app.tools.base import ApprovalDecision, ApprovalMode, ApprovalRequest, ToolContext
from app.tools.code.policy import suggest_allow_prefix
from app.tools.code.run_command import RunCommandTool
from app.tools.registry import ToolRegistry


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("npm run build", "npm run build"),
        ("npm run build -- --watch", "npm run build"),
        ("git commit -m 'x'", "git commit"),
        ("git add .", "git add"),
        ("pytest tests/test_a.py", "pytest"),
        ("python -m pytest -q", "python -m pytest"),
        ("python tools/gen.py --all", "python tools/gen.py"),
        (".venv/Scripts/python -m mypy app", "python -m mypy"),
        ("make build", "make build"),
        ("cargo build --release", "cargo build"),
    ],
)
def test_a_plain_command_gets_the_narrowest_useful_prefix(
    command: str, expected: str
) -> None:
    assert suggest_allow_prefix(command) == expected


@pytest.mark.parametrize(
    "command",
    [
        # Would stand for far more than what the user approved.
        "npm --version",
        "git --version",
        "npm run",
        "make",
        "python",
        "python -c 'print(1)'",
        "node -e 'x'",
        "bash -c 'rm x'",
        "python ../outside.py",
        # More than one thing, or something decided when it runs.
        "npm test && rm x",
        "npm test $(cat y)",
        "pytest > out.txt",
        "echo $HOME",
        # Asked about every time, by design.
        "rm x",
        "git push origin main",
        "curl https://example.com",
        "pip install requests",
        "npx something",
        "cat .env",
        # They run whatever comes after them.
        "xargs echo",
        "env python x.py",
        "nohup pytest",
        "timeout 5 pytest",
        "sudo ls",
        # They can delete, or run anything.
        "find . -delete",
        "find . -exec rm {} ;",
        "truncate -s 0 a.txt",
        # Someone's program at some path.
        "./deploy.sh",
        "tools/run.exe --now",
        "evil/pytest",
    ],
)
def test_nothing_is_offered_where_a_prefix_would_be_too_broad(command: str) -> None:
    assert suggest_allow_prefix(command) is None


class _Answers:
    """Answers every request the same way, and remembers what it was asked."""

    def __init__(self, decision: ApprovalDecision) -> None:
        self.decision = decision
        self.requests: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.requests.append(request)
        return self.decision


def _registry(tmp_path: Path, answers: _Answers) -> tuple[ToolRegistry, list[str]]:
    kept: list[str] = []

    async def keep(prefix: str) -> None:
        kept.append(prefix)

    ctx = ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path),
        approve=answers,
        approval_mode=ApprovalMode.AUTO,
        permission_policy={"shell_commands": "ask"},
        session_id="s1",
    )
    ctx.remember_command = keep
    registry = ToolRegistry(ctx)
    registry.register(RunCommandTool())
    return registry, kept


@pytest.mark.asyncio
async def test_always_allow_stops_the_next_question_and_is_kept(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=True, always_allow=True))
    registry, kept = _registry(tmp_path, answers)

    await registry.dispatch("run_command", '{"command": "echo one"}')
    assert [request.allow_prefix for request in answers.requests] == ["echo one"]
    assert kept == ["echo one"]

    # The same prefix with different arguments no longer asks.
    await registry.dispatch("run_command", '{"command": "echo one two"}')
    assert len(answers.requests) == 1


@pytest.mark.asyncio
async def test_an_allowed_find_still_asks_before_it_deletes(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False))
    registry, _ = _registry(tmp_path, answers)
    registry.context.allowed_commands = ("find",)

    await registry.dispatch("run_command", '{"command": "find . -delete"}')

    assert [request.kind for request in answers.requests] == ["destructive_command"]


@pytest.mark.asyncio
async def test_a_plain_approval_allows_nothing_further(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=True))
    registry, kept = _registry(tmp_path, answers)

    await registry.dispatch("run_command", '{"command": "echo one"}')
    await registry.dispatch("run_command", '{"command": "echo one"}')

    assert len(answers.requests) == 2
    assert kept == []


@pytest.mark.asyncio
async def test_always_allow_on_a_rejection_does_nothing(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False, always_allow=True))
    registry, kept = _registry(tmp_path, answers)

    await registry.dispatch("run_command", '{"command": "echo one"}')

    assert kept == []
    assert registry.context.allowed_commands == ()


@pytest.mark.asyncio
async def test_a_destructive_command_asks_even_if_its_prefix_is_listed(
    tmp_path: Path,
) -> None:
    answers = _Answers(ApprovalDecision(approved=False))
    registry, _ = _registry(tmp_path, answers)
    registry.context.allowed_commands = ("rm", "git")

    await registry.dispatch("run_command", '{"command": "rm a.txt"}')
    await registry.dispatch("run_command", '{"command": "git push origin main"}')

    assert [request.kind for request in answers.requests] == [
        "destructive_command",
        "destructive_command",
    ]


@pytest.mark.asyncio
async def test_a_protected_command_is_not_offered_for_good(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False))
    registry, _ = _registry(tmp_path, answers)

    await registry.dispatch("run_command", '{"command": "cat .env"}')

    assert answers.requests[0].kind == "protected_command"
    assert answers.requests[0].allow_prefix is None


@pytest.mark.asyncio
async def test_nothing_is_offered_where_it_could_not_be_kept(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False))
    registry, _ = _registry(tmp_path, answers)
    registry.context.remember_command = None

    await registry.dispatch("run_command", '{"command": "echo one"}')

    assert answers.requests[0].allow_prefix is None


@pytest.mark.asyncio
async def test_what_the_user_said_reaches_the_agent(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False, note="  use pytest instead "))
    registry, _ = _registry(tmp_path, answers)

    result = await registry.dispatch("run_command", '{"command": "echo one"}')

    assert not result.ok
    assert "not approved by the user" in (result.error or "")
    assert 'The user said: "use pytest instead"' in (result.error or "")


@pytest.mark.asyncio
async def test_a_blank_note_adds_nothing(tmp_path: Path) -> None:
    answers = _Answers(ApprovalDecision(approved=False, note="   "))
    registry, _ = _registry(tmp_path, answers)

    result = await registry.dispatch("run_command", '{"command": "echo one"}')

    assert "The user said" not in (result.error or "")
