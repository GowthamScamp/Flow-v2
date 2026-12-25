"""Secrets that reached the model without a file being named, or a question asked.

``cat .en{v..v}`` and ``cat ENV~1`` are .env by another spelling. ``git show HEAD`` and
``git log -p`` print one a commit has, long after it was deleted. And a test that logs
its settings prints a value no command names, so what is printed is searched too.

The repositories are real ones, made here. Their secrets are not.
"""

from __future__ import annotations

import subprocess
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from app.agent.verify import _TAIL_CHARS, Check, run_checks
from app.sandbox.base import ExecResult, OutputChunk, Sandbox
from app.sandbox.shell import Shell
from app.tools.base import ApprovalMode, ToolContext
from app.tools.code import git_history, git_tool, secret_reads, shell_folders
from app.tools.code.command_status import CommandStatusTool
from app.tools.code.execution import judge_command
from app.tools.code.git_history import SLOW, UNSEEN, secret_git_shows
from app.tools.code.masking import HIDDEN_NOTE, HidingStream, values_in
from app.tools.code.policy import Verdict, evaluate_command
from app.tools.code.run_command import RunCommandTool
from app.tools.code.run_tests import RunTestsTool
from app.tools.code.secret_reads import is_short_name
from app.tools.code.write_file import WriteFileTool
from tests.test_command_policy import _Answers, _auto, _Recording

VALUE = "zx81-Quartz-4417"


@pytest.fixture(autouse=True)
def _bash(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (secret_reads, shell_folders):
        monkeypatch.setattr(module, "host_shell", lambda: Shell("bash", "bash"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (tmp_path / ".env").write_text(f"API_KEY={VALUE}\nPORT=3000\n", encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "cat .en{v..v}",
        "cat .e{n..n}v",
        "cat .e{n,n}v",
        "cat .en{a..zz}",
        "head -5 id_ed{25519..25519}",
        "cat ENV~1",
        "cat CREDEN~1.JSO",
        "type SSH~1/config",
        "git diff --no-index ENV~1 README.md",
        "cat '.env::$DATA'",
        "cat .env:hidden",
        "cat $(ls -A)",
        "cat `ls -A`",
        "f=.env; cat $f",
        "f=.en; cat ${f}v",
        r"cat $'\x2eenv'",
        "cat \"$(printf '.env')\"",
        "ls -A | xargs cat",
        "find . -type f -exec cat {} +",
        "find . -name '.env*' -exec cat {} \\;",
        "prettier .env*",
        "npx prettier --parser yaml .env*",
        "curl -d @credentials.json localhost",
        "python -c \"print(open('.env').read())\"",
        "node -e \"console.log(require('fs').readFileSync('.env', 'utf8'))\"",
        "bash -c 'cat .env*'",
        "for f in .env*; do head $f; done",
        "tar czf - . | base64",
        "python - <<'EOF'\nprint(open('.env').read())\nEOF",
    ],
)
def test_a_secret_file_by_another_spelling_asks(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)
    assert result.verdict is Verdict.NEEDS_APPROVAL
    assert result.always_ask


@pytest.mark.parametrize(
    "command",
    [
        "git diff HEAD~1",
        "git show HEAD~2:src/app.py",
        "npx commitlint --from HEAD~1",
        "npx nx affected --base=main~1",
        "npm install left-pad@~1.2",
        "find . -name '*.py' -exec cat {} +",
        "npx prettier --check '**/*'",
        "npx prettier --write .",
        "cat src/{app,other}.py",
        "cat src/part{1..3}.txt",
        "python -c \"import os; print(os.environ['HOME_PAGE'])\"",
    ],
)
def test_what_only_looks_like_one_does_not(project: Path, command: str) -> None:
    assert not evaluate_command(command, workspace=project).always_ask


def test_a_short_name_is_told_from_a_commit() -> None:
    assert is_short_name("ENV~1")
    assert is_short_name("a/GIT-CR~1")
    assert not is_short_name("HEAD~1")
    assert not is_short_name("^~1.2.3")


# -- git -------------------------------------------------------------------------


def _git(folder: Path, *words: str) -> str:
    done = subprocess.run(
        [
            "git",
            "-c",
            "user.name=T",
            "-c",
            "user.email=t@example.com",
            "-c",
            "core.autocrlf=false",
            *words,
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout.strip()


def _commit(folder: Path, name: str, text: str | None) -> str:
    path = folder / name
    if text is None:
        path.unlink()
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    _git(folder, "add", "-A")
    _git(folder, "commit", "-q", "-m", f"Change {name}")
    return _git(folder, "rev-parse", "HEAD")


@pytest.fixture
def clean(tmp_path: Path) -> Path:
    """An ordinary repository: no secret in it, and none before."""

    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "src/app.py", "x = 1\n")
    _commit(tmp_path, ".env.example", "API_KEY=\n")
    _commit(tmp_path, "src/app.py", "x = 2\n")
    return tmp_path


@pytest.fixture
def leaky(tmp_path: Path) -> Path:
    """One where a secret was committed, deleted, and followed by ordinary work."""

    _git(tmp_path, "init", "-q")
    _commit(tmp_path, "src/app.py", "x = 1\n")
    _commit(tmp_path, "config/.env", f"API_KEY={VALUE}\n")
    _commit(tmp_path, "config/.env", None)
    _commit(tmp_path, "src/app.py", "x = 2\n")
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "git log -p",
        "git log --patch --all",
        "git log --pat",
        "git log -5 -U3",
        "git --no-pager log -p",
        "git show HEAD~1",
        "git show HEAD~2",
        "git show --stat -p HEAD~2",
        "git diff HEAD~3 HEAD~2",
        "git diff HEAD~3..HEAD~2",
        "git log -p --reflog",
        "git format-patch --stdout HEAD~3",
        "git archive HEAD~2",
        "git grep API_KEY HEAD~2",
        "git status && git show HEAD~2",
        "bash -c 'git show HEAD~2'",
        "git -C src show HEAD~2",
        "cd src && git show HEAD~2",
        "git --git-dir=other show HEAD",
        "git show HEAD~2 -- config",
        "git log -p -n 3",
        "git log -p -3",
        "git log -p --max-count=3 -- config",
        "git log -p --max-count 3",
        "git log -p -2 HEAD~1",
        "git log -p --author T -4",
        # Git knows no such name, so nothing says what it would show.
        "git show no-such-branch",
    ],
)
@pytest.mark.asyncio
async def test_a_secret_in_history_is_asked_about(leaky: Path, command: str) -> None:
    assert await secret_git_shows(command, leaky)


@pytest.mark.parametrize(
    "command",
    [
        "git show HEAD",
        "git show --stat HEAD~2",
        "git log --oneline -5",
        "git log --stat",
        "git log -p -1",
        "git log -p -n 1",
        "git log -p -3 -- src",
        "git diff",
        "git diff HEAD~1",
        "git diff --name-only HEAD~3",
        "git log -p -- src/app.py",
        "git diff HEAD~3 src/app.py",
        "git show HEAD:src/app.py",
        "git status",
        "git grep x src",
        'git commit -m "show the log"',
        "npm test",
    ],
)
@pytest.mark.asyncio
async def test_what_shows_no_secret_is_not(leaky: Path, command: str) -> None:
    assert await secret_git_shows(command, leaky) is None


@pytest.mark.parametrize(
    "command",
    ["git log -p", "git log -p --all", "git show HEAD~1", "git archive HEAD"],
)
@pytest.mark.asyncio
async def test_most_repositories_are_never_asked_about(
    clean: Path, command: str
) -> None:
    assert await secret_git_shows(command, clean) is None


@pytest.mark.asyncio
async def test_a_commit_no_branch_has_any_more_still_counts(clean: Path) -> None:
    lost = _commit(clean, ".env", f"API_KEY={VALUE}\n")
    _git(clean, "reset", "-q", "--hard", "HEAD~1")
    assert await secret_git_shows(f"git show {lost}", clean)
    blob = _git(clean, "rev-parse", f"{lost}:.env")
    assert await secret_git_shows(f"git show {blob}", clean)
    assert await secret_git_shows(f"git cat-file -p {blob}", clean)


@pytest.mark.asyncio
async def test_an_answer_lasts_until_a_branch_moves(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []
    run = git_history.run_git

    async def counted(git: str, root: Path, argv: list[str], limit: float) -> object:
        asked.append(argv[0])
        return await run(git, root, argv, limit)

    monkeypatch.setattr(git_history, "run_git", counted)
    assert await secret_git_shows("git log -p", clean) is None
    assert await secret_git_shows("git log -p", clean) is None
    assert asked.count("log") == 1

    _commit(clean, "certs/server.pem", "x\n")
    assert await secret_git_shows("git log -p", clean) == "certs/server.pem"


@pytest.mark.asyncio
async def test_a_few_commits_are_looked_at_without_all_the_others(
    leaky: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[list[str]] = []
    run = git_history.run_git

    async def noted(git: str, root: Path, argv: list[str], limit: float) -> object:
        asked.append(argv)
        return await run(git, root, argv, limit)

    monkeypatch.setattr(git_history, "run_git", noted)
    assert await secret_git_shows("git log -p -1", leaky) is None
    walks = [argv for argv in asked if argv[0] == "log"]
    assert walks[0][:3] == ["log", "--format=%H", "-1"]
    assert all("--no-walk" in argv for argv in walks[1:]) and len(walks) == 2


@pytest.mark.asyncio
async def test_git_that_cannot_be_started_is_said_so(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def gone(*_: object) -> None:
        raise FileNotFoundError("git.exe is gone")

    monkeypatch.setattr(git_history, "run_git", gone)
    assert await secret_git_shows("git show HEAD", clean) == UNSEEN
    ctx = ToolContext(workspace_dir=str(clean), permission_policy={"git_read": "allow"})
    result = await git_tool.GitTool().execute({"action": "show"}, ctx)
    assert not result.ok and "could not run git: git.exe is gone" in (
        result.error or ""
    )


@pytest.mark.asyncio
async def test_what_git_cannot_say_in_time_is_asked_about(
    clean: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(git_history, "LIMIT_S", 0.0)
    assert await secret_git_shows("git show HEAD", clean) == SLOW
    judged = await judge_command("git show HEAD", clean)
    assert judged.always_ask
    assert judged.reason == (
        "showing Git history that Git took too long to look through, which may hold "
        "secrets"
    )


@pytest.mark.parametrize("tool", [RunCommandTool(), RunTestsTool()])
@pytest.mark.asyncio
async def test_auto_asks_before_git_shows_a_secret(
    leaky: Path, tool: RunCommandTool | RunTestsTool
) -> None:
    answers, box = _Answers(approved=False), _Recording()
    result = await tool.execute(
        {"command": "git show HEAD~2"}, _auto(leaky, answers, box)
    )
    assert not result.ok
    assert "config/.env" in answers.seen[0].detail
    assert box.calls == []

    result = await tool.execute({"command": "git show HEAD"}, _auto(leaky, answers))
    assert result.ok
    assert len(answers.seen) == 1


@pytest.mark.asyncio
async def test_the_git_tool_asks_too_even_where_it_may_only_read(leaky: Path) -> None:
    answers = _Answers(approved=False)
    ctx = ToolContext(
        workspace_dir=str(leaky),
        approval_mode=ApprovalMode.READ_ONLY,
        approve=answers,
        permission_policy={"git_read": "allow"},
    )
    tool = git_tool.GitTool()
    result = await tool.execute({"action": "show", "revision": "HEAD~2"}, ctx)
    assert not result.ok
    assert [request.kind for request in answers.seen] == ["secret_read"]
    assert VALUE not in f"{result.output}{result.error}"

    assert (await tool.execute({"action": "show"}, ctx)).ok
    assert (await tool.execute({"action": "diff"}, ctx)).ok
    assert len(answers.seen) == 1

    # Staged, and by its name.
    (leaky / ".env").write_text(f"API_KEY={VALUE}\n", encoding="utf-8")
    _git(leaky, "add", "-A")
    for args in ({"staged": True}, {"path": ".env", "staged": True}):
        assert not (await tool.execute({"action": "diff", **args}, ctx)).ok
    assert len(answers.seen) == 3

    answers.approved = True
    shown = await tool.execute({"action": "diff", "staged": True}, ctx)
    assert VALUE in shown.output


# -- what is printed ---------------------------------------------------------------


def test_the_values_that_count_as_secrets() -> None:
    text = "\n".join(
        (
            f"API_KEY={VALUE}",
            f"export DB_PASSWORD='{VALUE}1'  # the real one",
            f'SESSION_SECRET="{VALUE}#2"',
            f"DATABASE_URL=postgres://app:{VALUE}3@db/x",
            f"SLACK_WEBHOOK_URL=https://hooks.example.com/{VALUE}",
            "PORT=3000",
            "TOKEN_TTL=86400000",
            "AUTH_URL=http://localhost:3000",
            "AUTHOR=Somebody Else",
            "POSTGRES_PASSWORD=postgres",
            "SHORT_KEY=abc",
            "NAME=not-a-secret",
            "SECRET_KEY=",
        )
    )
    assert sorted(values_in(".env", text)) == sorted(
        [
            VALUE,
            f"{VALUE}1",
            f"{VALUE}#2",
            f"{VALUE}3",
            f"https://hooks.example.com/{VALUE}",
        ]
    )
    assert values_in("secrets.json", f'{{"a": {{"token": "{VALUE}"}}}}') == [VALUE]
    assert values_in("secrets.yaml", f"client_secret: {VALUE}") == [VALUE]
    assert values_in(".npmrc", f"//r.example.com/:_authToken={VALUE}") == [VALUE]
    assert values_in(".netrc", f"machine x login y password {VALUE}") == [VALUE]
    key = "-----BEGIN " + f"PRIVATE KEY-----\n{'A1b2' * 16}\n-----END PRIVATE KEY-----"
    assert values_in("server.pem", key) == ["A1b2" * 16]


@pytest.mark.parametrize(
    "line",
    [
        "CACHE_KEY=my-project",
        "SESSION_DRIVER=filesystem",
        "AUTH_BACKEND=django.contrib.auth",
        "KEY_FOLDER=storage/framework/sessions",
        "SESSION_COOKIE=20261225",
        "PRIVATE_NOTE=see the readme",
    ],
)
def test_ordinary_values_are_not_taken_out_of_everything(line: str) -> None:
    assert values_in(".env", line) == []


@pytest.mark.parametrize(
    "line",
    [
        "DB_PASSWORD=correcthorse",
        "API_KEY=abcdefghij",
        "client_secret=12345678",
        "ACCESS_TOKEN=django.contrib.auth",
        "CACHE_KEY=a8Fk2-99xQ",
        "SESSION_SALT=qwertyuiopasdfghjkl",
    ],
)
def test_a_value_is_one_when_its_name_or_its_look_says_so(line: str) -> None:
    assert values_in(".env", line) == [line.partition("=")[2]]


def test_a_file_that_is_one_long_line_is_read_quickly() -> None:
    line = "Ab1/" * 16_000
    began = time.perf_counter()
    for name in ("server.key", "server.pem", ".env"):
        assert values_in(name, line) == []
        assert values_in(name, f"{line}==") == []
        assert values_in(name, f"API_KEY={line}") == [line]
    assert time.perf_counter() - began < 1
    # A key file with nothing else in it.
    assert values_in("config/master.key", f"{VALUE}\n") == [VALUE]


def test_output_in_pieces_is_held_back_only_where_a_value_may_begin() -> None:
    hiding = HidingStream(["zebra-one", "zebr"])
    shown = [hiding.take(piece) for piece in ("all fine\n", "a ze", "bra", "-o", "ne!")]
    assert shown == ["all fine\n", "a ", "", "", "[secret]!"]
    assert hiding.take("then ze") + hiding.rest() == "then ze"
    assert hiding.found
    plain = HidingStream([])
    assert plain.take("abc") == "abc" and plain.rest() == "" and not plain.found


class _Says(Sandbox):
    """Prints what it is told to, a piece at a time."""

    name = "says"

    def __init__(self, *pieces: str, errors: str = "") -> None:
        self.pieces, self.errors = pieces, errors

    async def stream(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> AsyncIterator[OutputChunk]:
        for piece in self.pieces:
            yield OutputChunk(stream="stdout", text=piece)
        if self.errors:
            yield OutputChunk(stream="stderr", text=self.errors)

    async def run(
        self, command: str, *, timeout_s: int = 60, network: bool = False
    ) -> ExecResult:
        return ExecResult(0, "".join(self.pieces), self.errors)

    def result_from_stream(self, stdout: str, stderr: str) -> ExecResult:
        return ExecResult(0, stdout, stderr)


@pytest.mark.asyncio
async def test_a_value_a_command_prints_does_not_reach_the_model(project: Path) -> None:
    box = _Says(f"port 3000 key={VALUE}\n", errors=f"bad key {VALUE}")
    for tool, args in (
        (RunCommandTool(), {"command": "npm test"}),
        (RunTestsTool(), {"command": "pytest"}),
    ):
        result = await tool.execute(args, _auto(project, _Answers(), box))
        assert VALUE not in result.output
        assert "port 3000 key=[secret]" in result.output
        assert result.output.count(HIDDEN_NOTE) == 1


@pytest.mark.asyncio
async def test_nor_when_it_comes_in_pieces_or_is_shown_as_it_runs(
    project: Path,
) -> None:
    live: list[str] = []
    saved: list[str] = []

    async def emit(_call: str, _tool: str, _stream: str, text: str) -> None:
        live.append(text)

    async def retain(_call: str, _tool: str, _stream: str, text: str) -> None:
        saved.append(text)

    box = _Says(f"one {VALUE}\n", f"two {VALUE[:6]}", f"{VALUE[6:]}\n")
    ctx = _auto(project, _Answers(), box)
    ctx.emit_output, ctx.retain_output = emit, retain
    result = await RunCommandTool().execute({"command": "npm test"}, ctx)
    assert VALUE not in result.output
    assert HIDDEN_NOTE in result.output
    # Not in one piece, nor in two that follow each other on the screen and on disk.
    assert "".join(live) == "one [secret]\ntwo [secret]\n"
    assert saved == live


@pytest.mark.asyncio
async def test_nor_when_a_check_after_an_edit_prints_it(project: Path) -> None:
    # Longer than what is kept of it, and cut in the middle of the value.
    box = _Says(f"key={VALUE}", "x" * (_TAIL_CHARS - 6))
    [result] = await run_checks(box, [Check("t", "npm test")], workspace=str(project))
    assert VALUE[-6:] not in result.output
    assert HIDDEN_NOTE in result.output


@pytest.mark.asyncio
async def test_output_without_one_is_left_as_it_is(project: Path) -> None:
    ctx = _auto(project, _Answers(), _Says("all good\n"))
    result = await RunCommandTool().execute({"command": "npm test"}, ctx)
    assert result.output == "exit code 0\nall good"


@pytest.mark.asyncio
async def test_one_command_looks_through_the_workspace_once(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    walks: list[Path] = []
    walk = secret_reads._secret_files

    def counted(workspace: Path) -> list[str]:
        walks.append(workspace)
        return walk(workspace)

    monkeypatch.setattr(secret_reads, "_secret_files", counted)
    tool, box = RunCommandTool(), _Says("ok\n")

    async def run(command: str) -> str:
        ctx = _auto(project, _Answers(), box)
        return (await tool.execute({"command": command}, ctx)).output

    # Three rules and the output need the list of this one.
    await run("grep -rn TODO .")
    assert len(walks) == 1
    await run("grep -rn TODO .")
    assert len(walks) == 1
    # What may have made a file is followed by one more look.
    await run("npm test")
    assert len(walks) == 2


@pytest.mark.asyncio
async def test_a_secret_file_flow_or_a_command_has_just_written_is_known(
    project: Path,
) -> None:
    (project / ".env").unlink()
    ctx = _auto(project, _Answers(), _Says(f"{VALUE}\n"))
    tool = RunCommandTool()
    assert VALUE in (await tool.execute({"command": "ls"}, ctx)).output

    args = {"file_path": "config/.env", "content": f"API_KEY={VALUE}\n"}
    assert (await WriteFileTool().execute(args, ctx)).ok
    assert VALUE not in (await tool.execute({"command": "ls"}, ctx)).output
    (project / "config" / ".env").unlink()

    class Makes(_Says):
        async def run(
            self, command: str, *, timeout_s: int = 60, network: bool = False
        ) -> ExecResult:
            (project / ".env").write_text(f"API_KEY={VALUE}\n", encoding="utf-8")
            return await super().run(command)

    ctx = _auto(project, _Answers(), Makes(f"{VALUE}\n"))
    assert VALUE not in (await tool.execute({"command": "npm test"}, ctx)).output
    assert evaluate_command("cat .env*", workspace=project).always_ask


@pytest.mark.asyncio
async def test_a_background_command_hides_them_too(project: Path) -> None:
    ctx = _auto(project, _Answers(), _Says(f"listening, key {VALUE}\n"))
    started = await RunCommandTool().execute(
        {"command": "npm test", "background": True}, ctx
    )
    assert started.ok
    item = ctx.background.get("bg-1")
    assert item is not None and item.task is not None
    await item.task
    result = await CommandStatusTool().execute({"id": "bg-1"}, ctx)
    assert VALUE not in result.output
    assert "key [secret]" in result.output
