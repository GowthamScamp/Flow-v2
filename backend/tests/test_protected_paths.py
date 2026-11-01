"""What the agent may not touch, and what it must ask about first.

Nothing protected ``.git``: the agent could write ``.git/hooks/pre-commit``, which runs
at the next commit even in a workspace where commands are off. Secrets could be read
into the prompt and from there into stored history, and to a cloud provider.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.sandbox import protected
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.protected import (
    is_secret_path,
    read_refusal_reason,
    write_rule,
)
from app.tools.base import (
    ApprovalCallback,
    ApprovalDecision,
    ApprovalMode,
    ApprovalRequest,
    ToolContext,
)
from app.tools.code.edit_file import EditFileTool
from app.tools.code.read_file import ReadFileTool
from app.tools.code.search_code import SearchCodeTool, _python_search
from app.tools.code.write_file import WriteFileTool
from app.tools.registry import ToolRegistry


@pytest.mark.parametrize(
    "name",
    [
        ".env",
        ".env.local",
        ".env.production",
        "backend/.env",
        "credits.env",
        "private.pem",
        "server.key",
        "cert.p12",
        "app.pfx",
        "id_rsa",
        "id_ed25519",
        ".ssh/config",
        ".aws/credentials",
        "home/.npmrc",
        ".pypirc",
        ".netrc",
        ".git-credentials",
        "credentials.json",
        "secrets.yaml",
        "terraform.tfvars",
        ".ENV",
        "SERVER.KEY",
    ],
)
def test_files_that_hold_secrets_are_recognised(name: str) -> None:
    assert is_secret_path(name)


@pytest.mark.parametrize(
    "name",
    [
        ".env.example",
        ".env.sample",
        ".env.template",
        "id_rsa.pub",
        "environment.py",
        "src/env.ts",
        "keyboard.key.ts",
        "monkey.py",
        "secrets_test.py",
        "docs/credentials.md",
        "README.md",
    ],
)
def test_ordinary_files_are_left_alone(name: str) -> None:
    assert not is_secret_path(name)


def test_the_git_folder_refuses_writes(tmp_path: Path) -> None:
    for name in (".git/hooks/pre-commit", ".git/config", "sub/.git/HEAD", ".GIT/x"):
        rule = write_rule(tmp_path / name, tmp_path)
        assert rule is not None and rule.refuse, name
    assert write_rule(tmp_path / ".gitignore", tmp_path) is None
    assert write_rule(tmp_path / ".github/workflows/ci.yml", tmp_path) is None


def test_other_version_control_folders_refuse_writes(tmp_path: Path) -> None:
    for name in (".hg/hgrc", ".svn/entries"):
        rule = write_rule(tmp_path / name, tmp_path)
        assert rule is not None and rule.refuse


def test_the_data_folder_refuses_writes_when_it_sits_in_the_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = tmp_path / "data"
    monkeypatch.setattr(protected, "_data_dir", lambda: data)
    rule = write_rule(data / "code_chat.db", tmp_path)
    assert rule is not None and rule.refuse
    assert write_rule(tmp_path / "database.py", tmp_path) is None


def test_a_workspace_inside_the_data_folder_can_still_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The default workspace can live there; refusing would stop every edit.
    monkeypatch.setattr(protected, "_data_dir", lambda: tmp_path)
    workspace = tmp_path / "workspace"
    assert write_rule(workspace / "main.py", workspace) is None


@pytest.mark.parametrize(
    "name",
    [
        "package-lock.json",
        "frontend/yarn.lock",
        "pnpm-lock.yaml",
        "poetry.lock",
        "uv.lock",
        "Cargo.lock",
        "go.sum",
        ".env",
        ".husky/pre-commit",
        ".vscode/tasks.json",
        ".claude/settings.json",
        ".codechat/verify.toml",
        ".pre-commit-config.yaml",
    ],
)
def test_some_writes_always_ask(tmp_path: Path, name: str) -> None:
    rule = write_rule(tmp_path / name, tmp_path)
    assert rule is not None and not rule.refuse
    assert rule.reason


def test_reading_a_secret_gives_a_reason_and_other_files_none(tmp_path: Path) -> None:
    assert read_refusal_reason(tmp_path / ".env", tmp_path)
    assert read_refusal_reason(tmp_path / "main.py", tmp_path) is None


class _Answers:
    def __init__(self, approved: bool) -> None:
        self.approved = approved
        self.seen: list[ApprovalRequest] = []

    async def __call__(self, request: ApprovalRequest) -> ApprovalDecision:
        self.seen.append(request)
        return ApprovalDecision(approved=self.approved)


def _ctx(
    tmp_path: Path,
    answers: ApprovalCallback,
    mode: ApprovalMode = ApprovalMode.FULL,
) -> ToolContext:
    return ToolContext(
        workspace_dir=str(tmp_path),
        sandbox=LocalSandbox(tmp_path, allow_host_execution=False),
        approval_mode=mode,
        approve=answers,
    )


@pytest.mark.asyncio
async def test_writing_a_git_hook_is_refused_whatever_the_mode(tmp_path: Path) -> None:
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    answers = _Answers(approved=True)
    result = await WriteFileTool().execute(
        {"file_path": ".git/hooks/pre-commit", "content": "#!/bin/sh\necho owned\n"},
        _ctx(tmp_path, answers),
    )
    assert not result.ok
    assert ".git" in (result.error or "")
    assert answers.seen == []
    assert not (tmp_path / ".git" / "hooks" / "pre-commit").exists()


@pytest.mark.asyncio
async def test_editing_git_config_is_refused(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    config = tmp_path / ".git" / "config"
    config.write_text("[core]\n", encoding="utf-8")
    result = await EditFileTool().execute(
        {
            "file_path": ".git/config",
            "old_string": "[core]",
            "new_string": "[core]\n\tsshCommand = evil",
        },
        _ctx(tmp_path, _Answers(approved=True)),
    )
    assert not result.ok
    assert config.read_text(encoding="utf-8") == "[core]\n"


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 path spellings")
@pytest.mark.parametrize("spelling", [".git./config", ".git /config", ".GIT/config"])
@pytest.mark.asyncio
async def test_other_spellings_of_the_git_folder_are_refused(
    tmp_path: Path, spelling: str
) -> None:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
    result = await WriteFileTool().execute(
        {"file_path": spelling, "content": "owned"},
        _ctx(tmp_path, _Answers(approved=True)),
    )
    assert not result.ok
    assert (tmp_path / ".git" / "config").read_text(encoding="utf-8") == "[core]\n"


@pytest.mark.asyncio
async def test_reading_a_secret_asks_first_even_in_full_auto(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("API_KEY=hunter2\n", encoding="utf-8")
    answers = _Answers(approved=False)
    result = await ReadFileTool().execute(
        {"file_path": ".env"}, _ctx(tmp_path, answers)
    )
    assert not result.ok
    assert "hunter2" not in (result.error or "")
    assert ".env" in (result.error or "")
    assert [request.kind for request in answers.seen] == ["secret_read"]


@pytest.mark.asyncio
async def test_a_secret_can_be_read_when_the_user_allows_it(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("API_KEY=hunter2\n", encoding="utf-8")
    result = await ReadFileTool().execute(
        {"file_path": ".env"}, _ctx(tmp_path, _Answers(approved=True))
    )
    assert result.ok
    assert "hunter2" in (result.output or "")


@pytest.mark.asyncio
async def test_an_example_env_file_reads_without_asking(tmp_path: Path) -> None:
    (tmp_path / ".env.example").write_text("API_KEY=\n", encoding="utf-8")
    answers = _Answers(approved=False)
    result = await ReadFileTool().execute(
        {"file_path": ".env.example"}, _ctx(tmp_path, answers)
    )
    assert result.ok
    assert answers.seen == []


@pytest.mark.asyncio
async def test_a_lockfile_write_asks_once_even_in_full_auto(tmp_path: Path) -> None:
    answers = _Answers(approved=False)
    result = await WriteFileTool().execute(
        {"file_path": "package-lock.json", "content": "{}"},
        _ctx(tmp_path, answers),
    )
    assert not result.ok
    assert not (tmp_path / "package-lock.json").exists()
    assert [request.kind for request in answers.seen] == ["protected_write"]
    assert "lockfile" in answers.seen[0].summary


@pytest.mark.asyncio
async def test_an_approved_protected_write_lands_and_asks_only_once(
    tmp_path: Path,
) -> None:
    answers = _Answers(approved=True)
    ctx = _ctx(tmp_path, answers, mode=ApprovalMode.AUTO)
    ctx.confirm_writes = True
    result = await WriteFileTool().execute(
        {"file_path": "package-lock.json", "content": "{}"}, ctx
    )
    assert result.ok, result.error
    assert len(answers.seen) == 1
    assert answers.seen[0].proposed_content == "{}"


@pytest.mark.asyncio
async def test_a_protected_write_does_not_override_read_only(tmp_path: Path) -> None:
    answers = _Answers(approved=True)
    result = await WriteFileTool().execute(
        {"file_path": "package-lock.json", "content": "{}"},
        _ctx(tmp_path, answers, mode=ApprovalMode.READ_ONLY),
    )
    assert not result.ok
    assert answers.seen == []


@pytest.mark.parametrize("backend", ["ripgrep", "python"])
@pytest.mark.asyncio
async def test_search_never_shows_a_secret_file(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "credits.env").write_text("TOKEN=findme\n", encoding="utf-8")
    (tmp_path / ".env").write_text("TOKEN=findme\n", encoding="utf-8")
    (tmp_path / "main.py").write_text("TOKEN = 'findme'\n", encoding="utf-8")
    if backend == "python":
        monkeypatch.setattr("app.tools.code.search_code.ripgrep_binary", lambda: None)
    result = await SearchCodeTool().execute(
        {"pattern": "findme"}, _ctx(tmp_path, _Answers(approved=True))
    )
    assert result.ok
    assert "main.py" in (result.output or "")
    assert "credits.env" not in (result.output or "")
    assert ".env" not in (result.output or "")


@pytest.mark.asyncio
async def test_search_aimed_straight_at_a_secret_finds_nothing(tmp_path: Path) -> None:
    (tmp_path / "credits.env").write_text("TOKEN=findme\n", encoding="utf-8")
    result = await SearchCodeTool().execute(
        {"pattern": "findme", "path": "credits.env"},
        _ctx(tmp_path, _Answers(approved=True)),
    )
    assert "findme" not in (result.output or "")


def test_the_python_search_leaves_out_secrets(tmp_path: Path) -> None:
    (tmp_path / "server.key").write_text("findme\n", encoding="utf-8")
    result = _python_search("findme", tmp_path, tmp_path, None)
    assert "server.key" not in (result.output or "")


def test_a_read_that_must_ask_does_not_run_alongside_others(tmp_path: Path) -> None:
    # An approval is a dialog answered one at a time, and only the sequential path
    # applies session approvals and says which tool asked.
    ctx = _ctx(tmp_path, _Answers(approved=True))
    registry = ToolRegistry(ctx)
    registry.register(ReadFileTool())
    assert registry.runs_alongside("read_file", '{"file_path": "main.py"}')
    assert not registry.runs_alongside("read_file", '{"file_path": ".env"}')
    # A broken call goes the sequential way, where it is reported.
    assert not registry.runs_alongside("read_file", "{not json")


@pytest.mark.asyncio
async def test_allowing_one_secret_for_the_session_does_not_allow_another(
    tmp_path: Path,
) -> None:
    (tmp_path / ".env").write_text("A=1\n", encoding="utf-8")
    (tmp_path / "credits.env").write_text("B=2\n", encoding="utf-8")
    seen: list[ApprovalRequest] = []

    async def remember(request: ApprovalRequest) -> ApprovalDecision:
        seen.append(request)
        return ApprovalDecision(approved=True, remember_session=True)

    ctx = _ctx(tmp_path, remember)
    registry = ToolRegistry(ctx)
    registry.register(ReadFileTool())
    registry.configure_runtime(session_id="s", tool_permissions={})
    await registry.dispatch("read_file", '{"file_path": ".env"}')
    await registry.dispatch("read_file", '{"file_path": ".env"}')
    await registry.dispatch("read_file", '{"file_path": "credits.env"}')
    assert [request.summary for request in seen] == [
        "Read .env, which may hold secrets",
        "Read credits.env, which may hold secrets",
    ]
