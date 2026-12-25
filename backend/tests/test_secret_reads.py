"""Commands that print a secret file without naming it.

``cat .env`` asked, and ``cat .env*``, ``grep -rn API_KEY .`` and
``rg --hidden --no-ignore token`` ran in Auto mode without a question and sent its
lines to the model. The same searches for something else are everyday work, and still
run without one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.sandbox.shell import POWERSHELL, Shell
from app.tools.code import secret_reads, shell_folders
from app.tools.code.policy import (
    DEFAULT_SAFE_COMMANDS,
    Verdict,
    command_allowlisted,
    command_only_reads,
    evaluate_command,
)
from app.tools.code.shell_parse import parse_command


@pytest.fixture(autouse=True)
def _bash(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (secret_reads, shell_folders):
        monkeypatch.setattr(module, "host_shell", lambda: Shell("bash", "bash"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """An ordinary repository with an .env that .gitignore names."""

    files = {
        ".gitignore": ".env\n",
        ".env": "API_KEY=abc123\nDB_TOKEN = 'xyz'\n",
        ".env.example": "API_KEY=\n",
        "README.md": "Set API_KEY first.\n",
        "package.json": "{}\n",
        "src/app.py": "import os\nAPI_KEY = os.environ['API_KEY']  # TODO\n",
        "config/dev.env": "PASSWORD=hunter2\n",
        "config/settings.json": "{}\n",
        # In two parts, so the repository's own secret scan does not take it for one.
        "certs/server.pem": "-----BEGIN " + "PRIVATE KEY-----\n",
        "node_modules/pkg/.npmrc": "API_KEY=theirs\n",
    }
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (tmp_path / ".git").mkdir()
    return tmp_path


PRINTS_A_SECRET = [
    "grep -rn API_KEY .",
    "grep -rn api_key -i",
    "grep -R API_KEY",
    "grep --recursive API_KEY .",
    "grep --recurs API_KEY .",
    "grep -d recurse API_KEY .",
    "grep -rnE 'API_(KEY|TOKEN)' .",
    r"grep -rn 'API_KEY\|SECRET' .",
    "grep -rn '^[A-Z_]*=' .",
    "grep -rn '' .",
    r"grep -rP '\x41PI_KEY' .",
    "grep -rnv zzz .",
    "grep -rn -e zzz -e API_KEY .",
    "grep -rn --rege=API_KEY .",
    "grep -rn PASSWORD config",
    "grep -rn PASSWORD ./config/",
    r"grep -rn PASSWORD .\config",
    "cd config && grep -rn PASSWORD .",
    "grep -rn API_KEY . --include='*.env'",
    "grep API_KEY .env*",
    "grep PASSWORD config/*",
    "egrep -r API_KEY .",
    "git status && grep -rn API_KEY .",
    "rg --hidden --no-ignore -n TOKEN",
    "rg -uu TOKEN",
    "rg -uuu TOKEN .",
    "rg -L --hidden --no-ignore TOKEN",
    "rg -g '.env*' TOKEN",
    # In either case where the command says so.
    "grep -rni api_key .",
    "grep -rn --ignore-case api_key .",
    "rg -uu -i token",
    "rg -uu -S token",
    "rg -uu '(?i)token'",
    # The shell stays where it is: there is no such folder, or the ``cd`` was in a
    # shell of its own.
    "cd nosuch; cat .env*",
    "cd nosuch\ngrep -rn API_KEY .",
    "(cd src) && cat .env*",
    "(cd src); cat .env*",
    "cd src | cat .env*",
    "echo $(cd src; ls) && cat .env*",
    "test -d nosuch && cd src; cat .env*",
    "cd src; cd -; cat .env*",
    "pushd src; popd; cat .env*",
    'cd src; cd "$(git rev-parse --show-toplevel)"; cat .env*',
    # And where it goes: in the shell that went there, or by another spelling.
    "(cd certs && cat *)",
    "cd -- certs && cat *",
    "{ cd certs; cat *; }",
    # Inside what the shell runs over and over, or only if.
    "if true; then cat .env*; fi",
    'for f in .env*; do echo "$f"; cat "$f"; done',
    "for f in certs/*; do grep PRIVATE ${f}; done",
    # Kinds of file, and options that print every line.
    "rg -uu -t sh API_KEY",
    "rg -uu --passthrough zzz",
    "grep -r --inv zzz .",
    "git blame certs/*",
    "git grep -n PASSWORD",
    "git grep PASSWORD -- config",
    "git grep --no-index API_KEY",
    "rg --glob='*.env' API_KEY",
    "rg PASSWORD config --no-ignore",
    "rg -e 'BEGIN PRIVATE' certs",
    "cat .env*",
    "cat .e?v",
    "cat .[e]nv",
    "cat .[^x]nv",
    "cat .{env,example}",
    "cat ./.env* | head",
    "cat certs/*",
    "cat config/*.env",
    "cat **/*.pem",
    "cd config && cat *",
    "head -5 .env*",
    "tail -n +1 .*",
    "CI=1 cat .env*",
    "diff -r config other",
    "git diff --no-index other .",
    "sort < .env*",
    "findstr /s /i api_key *.env",
    "findstr /sin password *.*",
    "Select-String -Path .env* -Pattern x",
    "Get-ChildItem -Recurse | Select-String API_KEY",
    # Bash reads .env for each of these too.
    r"cat .en\v",
]


@pytest.mark.parametrize("command", PRINTS_A_SECRET)
def test_printing_a_secret_file_asks_in_every_mode(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)

    assert result.verdict is Verdict.NEEDS_APPROVAL
    assert result.always_ask
    assert "may hold secrets" in result.reason


EVERYDAY = [
    # Searches that find nothing in a secret file.
    "grep -rn TODO .",
    "grep -rn 'def main' .",
    "grep -rn 'import os' src",
    r"grep -rn 'TODO\|FIXME' .",
    r"grep -rnE 'class \w+Service' .",
    r"grep -rn 'os\.environ' .",
    "grep -rn 'useState(' .",
    "grep -rn foo . --include='*.py'",
    # The word is there, and the file is not read, or only its name is shown.
    "grep -rn API_KEY src",
    "grep -rn API_KEY . --include='*.py'",
    "grep -rn API_KEY . --include=*.{py,md}",
    "grep -rn API_KEY . --exclude='.env*' --exclude-dir=certs",
    "grep -rln API_KEY .",
    "grep -n API_KEY src/app.py",
    "grep API_KEY *.md",
    "grep API_KEY *",
    "rg API_KEY",
    "rg -n API_KEY src",
    "rg API_KEY -t py",
    "rg API_KEY -g '*.py'",
    "rg --hidden API_KEY",
    "rg --hidden --no-ignore TODO",
    "rg -uu -l API_KEY",
    "rg --files",
    "git log --oneline | rg API_KEY",
    "git log --oneline | grep -i key",
    # As it is written, in capitals or not: grep and rg find nothing in .env.
    "grep -rn api_key .",
    "grep -rn password .",
    "rg -uu token",
    # What a search looks for is no file.
    "grep -rn 'process.env' src",
    "grep -rn process.env.PORT src",
    "rg -n import.meta.env src",
    "rg 'process.env' src",
    "ls -a | grep .env",
    "grep -rn '../utils' src",
    "grep -rn '/api/v1' src",
    # Wildcards that stand for no such file.
    "cat *.md",
    "cat src/*.py",
    "cat *",
    "cat config/*.json",
    "head -20 src/*.py",
    "tail -n 5 *.md",
    "cat package.json README.md",
    "cat .env.example",
    "diff src/app.py README.md",
    "git diff",
    "git diff -- '*.py'",
    # These print names.
    "ls -la",
    "ls certs/*",
    "ls .*",
    "wc -l src/*.py",
    "echo *",
    "npx prettier --check '**/*.json'",
    "npx eslint 'src/**/*.ts'",
    "ruff check .",
    "pytest -q tests/*",
    "cd src && cat *.py",
    "cd src && cat *",
    "(cd src && cat *)",
    "git log --oneline -5",
    "git diff HEAD~1 -- src/app.py",
    "grep 'x$' README.md",
    'echo "it costs 5$"',
]


@pytest.mark.parametrize("command", EVERYDAY)
def test_everyday_commands_still_run_without_a_question(
    project: Path, command: str
) -> None:
    result = evaluate_command(command, workspace=project)

    assert result.verdict is Verdict.ALLOW, result.reason
    assert command_allowlisted(command, DEFAULT_SAFE_COMMANDS, workspace=project)


@pytest.mark.parametrize(
    "command",
    [
        "git grep -n process.env",
        # In .env, which .gitignore names.
        "git grep -n API_KEY",
        "mkdir -p out && cd out && cat ../README.md",
        "for f in src/*.py; do cat $f; done",
        "for f in *.json; do cat $f; done",
        "npm install && cd src && cat *",
        "Get-ChildItem -Recurse | Select-String TODO",
    ],
)
def test_so_do_those_no_list_names(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)

    assert result.verdict is Verdict.ALLOW, result.reason


@pytest.mark.parametrize(
    "command", ["cat .env*", "grep -rn API_KEY .", "rg --hidden --no-ignore -n TOKEN"]
)
def test_with_no_secret_file_there_is_nothing_to_ask(
    tmp_path: Path, command: str
) -> None:
    (tmp_path / "app.py").write_text("API_KEY = token = 1\n", encoding="utf-8")

    assert evaluate_command(command, workspace=tmp_path).verdict is Verdict.ALLOW


def test_an_ignored_file_counts_only_where_ripgrep_reads_it(project: Path) -> None:
    (project / "secrets.json").write_text('{"token": 1}', encoding="utf-8")
    command = "rg token"
    assert evaluate_command(command, workspace=project).always_ask

    (project / ".gitignore").write_text(".env\nsecrets.json\n", encoding="utf-8")
    assert not evaluate_command(command, workspace=project).always_ask

    # Taken back, by a rule nearer to the file or a later one.
    (project / ".gitignore").write_text("*.json\n!secrets.json\n", encoding="utf-8")
    assert evaluate_command(command, workspace=project).always_ask

    # Outside a repository ripgrep pays .gitignore no heed.
    (project / ".gitignore").write_text("secrets.json\n", encoding="utf-8")
    (project / ".git").rmdir()
    assert evaluate_command(command, workspace=project).always_ask


@pytest.mark.parametrize(
    "command",
    [
        "git show HEAD:secrets.json",
        "git show :secrets.json",
        "git log -L 1,3:secrets.json",
        "git log -L1,3:secrets.json",
        "git cat-file -p HEAD:config/secrets.json",
    ],
)
def test_a_secret_file_git_shows_by_another_spelling_is_asked_about(
    project: Path, command: str
) -> None:
    assert evaluate_command(command, workspace=project).always_ask


def test_what_a_search_looks_for_hides_no_file_it_looks_in(project: Path) -> None:
    for command in (
        "grep API_KEY .env",
        "grep -e API_KEY .env",
        "grep --regexp=API_KEY .env",
        "grep -A 2 API_KEY .env",
        "grep -f words.txt .env",
        "grep .env .env",
        "rg API_KEY .env",
        "rg -g .env API_KEY",
        "then grep API_KEY .env",
        "git grep --no-index API_KEY .env",
        "grep API_KEY ../other.txt",
        "rg API_KEY C:/Windows/win.ini",
    ):
        assert evaluate_command(command, workspace=project).always_ask, command


def test_a_cd_in_a_group_lasts_in_powershell(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    command = "(cd certs); cat *"
    assert not evaluate_command(command, workspace=project).always_ask
    monkeypatch.setattr(shell_folders, "host_shell", lambda: POWERSHELL)
    assert evaluate_command(command, workspace=project).always_ask


def test_a_star_takes_in_hidden_files_in_powershell(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert not evaluate_command("cat *", workspace=project).always_ask
    monkeypatch.setattr(secret_reads, "host_shell", lambda: POWERSHELL)
    assert evaluate_command("cat *", workspace=project).always_ask


def test_a_word_bash_works_out_is_on_no_list(tmp_path: Path) -> None:
    command = r"cat $'\x2eenv'"

    assert parse_command(command).commands[0].expands
    assert not command_allowlisted(command, DEFAULT_SAFE_COMMANDS, workspace=tmp_path)


@pytest.mark.parametrize(
    ("command", "names"),
    [
        ("echo x > CLAUDE.md", "CLAUDE.md"),
        ("echo x >> docs/AGENTS.md", "AGENTS.md"),
        ("cat a.json > .vscode/tasks.json", "tasks.json"),
        ("echo x > .husky/pre-commit", "pre-commit"),
        ("echo x > package-lock.json", "lockfile"),
        ("echo x > uv.lock", "lockfile"),
        ("cat a | tee CLAUDE.md", "CLAUDE.md"),
        ("cd .vscode && echo x > tasks.json", "tasks.json"),
        ("ls &> .pre-commit-config.yaml", "commands"),
        (r"echo x > .vscode\tasks.json", "tasks.json"),
    ],
)
def test_a_redirect_into_a_protected_file_asks_as_write_file_does(
    tmp_path: Path, command: str, names: str
) -> None:
    result = evaluate_command(command, workspace=tmp_path)

    assert result.verdict is Verdict.NEEDS_APPROVAL
    assert result.always_ask
    assert names in result.reason
    assert not command_allowlisted(command, DEFAULT_SAFE_COMMANDS, workspace=tmp_path)


@pytest.mark.parametrize(
    "command",
    [
        "cat CLAUDE.md",
        "cat package-lock.json | head -5",
        "cat .vscode/tasks.json",
        "echo x > notes.md",
        "pytest > out.txt 2>&1",
        "git log > history.txt",
        "cat < CLAUDE.md",
        "ls | tee files.txt",
        "cd .vscode && cd .. && echo x > tasks.json",
    ],
)
def test_reading_them_and_writing_beside_them_does_not(
    tmp_path: Path, command: str
) -> None:
    assert evaluate_command(command, workspace=tmp_path).verdict is Verdict.ALLOW


@pytest.mark.parametrize(
    "command",
    [
        "rg --pre ./x.sh foo",
        "rg --pre=./x.sh foo",
        "rg --hostname-bin ./x.sh foo",
        "git remote -v remove origin",
        "git remote -v add evil https://example.com/x.git",
        "git remote -v show origin",
        "git diff --outp=x.txt",
        "git log --output=x.txt",
    ],
)
def test_what_runs_or_changes_something_is_no_read(
    tmp_path: Path, command: str
) -> None:
    assert not command_allowlisted(command, DEFAULT_SAFE_COMMANDS, workspace=tmp_path)
    assert not command_only_reads(command, workspace=tmp_path)


@pytest.mark.parametrize(
    "command",
    [
        "rg --pretty foo",
        "rg -p foo",
        "git remote -v",
        "git remote -v | head -2",
        "git log --oneline --extended-regexp --grep=fix",
        "git diff --stat",
    ],
)
def test_their_harmless_neighbours_still_are(tmp_path: Path, command: str) -> None:
    assert command_allowlisted(command, DEFAULT_SAFE_COMMANDS, workspace=tmp_path)
    assert command_only_reads(command, workspace=tmp_path)
