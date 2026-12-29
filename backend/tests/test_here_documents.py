"""A here-document is text, except where a shell runs it or what is in it.

``print(rows[0])`` in ``python - <<'EOF'`` was read as a shell would read a command:
what stood in the parentheses became a program that a wildcard decides, and every mode
asked. So did a commit message with brackets. The text is left alone now. What Bash
does run is still judged: ``$( )`` in a text whose end word has no quotes, the lines
after the end, and a script the same line writes and starts. Each command here is
judged and none is run.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.sandbox.shell import Shell
from app.tools.code import secret_reads, shell_folders, shell_reading
from app.tools.code.policy import (
    DEFAULT_SAFE_COMMANDS,
    Verdict,
    command_allowlisted,
    evaluate_command,
)
from app.tools.code.shell_parse import parse_command


@pytest.fixture(autouse=True)
def _bash(monkeypatch: pytest.MonkeyPatch) -> None:
    for module in (secret_reads, shell_folders, shell_reading):
        monkeypatch.setattr(module, "host_shell", lambda: Shell("bash", "bash"))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    for name, text in {
        ".env": "API_KEY=abc12345xyz\n",
        "src/app.py": "print('hi')\n",
        "README.md": "hello\n",
    }.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return tmp_path


def _stopped(command: str, project: Path) -> bool:
    result = evaluate_command(command, workspace=project)
    return result.verdict is Verdict.DENY or result.always_ask


ORDINARY = {
    "python": """python - <<'EOF'
import glob, sys, re
rows = [1, 2]
print(rows[0], sys.argv[1:], len(glob.glob('*.py')))
print({k: v for k, v in zip("ab", rows)}, f"{rows[0]:>5}")
if rows and (rows[0] or rows[1]):
    print("don't stop", re.sub(r'x+', '', 'a1'))
EOF""",
    "python file": """cat > app.py <<'EOF'
from fastapi import FastAPI
app = FastAPI()

@app.get("/users/{user_id}")
def read(user_id: int, q: str | None = None):
    return items[0] if q else {"path": "/home", "file": "/media/a.png"}
EOF""",
    "python tests": """python - <<'EOF'
from app import client
assert client.get('/users/1').status_code == 200
assert client.get("/home").text and client.get('/media/a.png')
EOF""",
    "javascript": """cat > src/index.js <<'EOF'
const items = [1, 2, 3];
console.log(items[0], `${items.length} items`);
app.get('/users/:id', (req, res) => { res.json(items.map((x) => x * 2)); });
// it's a comment
EOF""",
    "sql": """sqlite3 app.db <<'EOF'
SELECT count(*), max(id) FROM users WHERE name LIKE '%a%' AND id > 5;
INSERT INTO t (a, b) VALUES (1, 'it''s');
EOF""",
    "yaml": """cat > docker-compose.yml <<EOF
services:
  web:
    image: node:20
    ports: ["3000:3000"]
    volumes:
      - ./data:/var/lib/data
    environment:
      - HOME=/app
EOF""",
    "dockerfile": """cat > Dockerfile <<'EOF'
FROM python:3.12-slim
WORKDIR /app
COPY .env.example /app/.env
RUN chmod -R 755 /app && ln -s /usr/bin/python3 /usr/local/bin/py
CMD ["python", "-m", "app"]
EOF""",
    "markdown": """cat > README.md <<'EOF'
# Project (draft)

* See [the docs](https://example.com/docs) and `src/app.py[0]`.
* Don't commit `.env`; keep keys in ~/.config/app.

```bash
$ export NAME="x"
$NAME --help | tee out.txt
```
EOF""",
    "commit": """git commit -m "$(cat <<'EOF'
fix(api): don't return rows[0] for an empty list (#12)

- read(user_id) says "not found"; see docs/api.md (section 2)
- $HOME is no longer used
EOF
)\"""",
    "shell file": """cat > scripts/run.sh <<'EOF'
#!/bin/bash
cd "$(dirname "$0")"
$PYTHON -m app "$@"
EOF
chmod +x scripts/run.sh""",
    "tabs": "cat > a.txt <<-EOF\n\tone (two)\n\tEOF\nnpm test",
    "long": "\n".join(
        (
            "cat > data.csv <<'EOF'",
            *(f"row {at}, (x), $y, '" for at in range(900)),
            "EOF",
        )
    ),
}


#: Code that names a page of a website by the path of a folder: ``/home`` and
#: ``/media`` are folders on Linux, ``/Users`` on macOS. Where the folders are on
#: ``C:`` it is a page; elsewhere nobody can tell, so it is asked about.
PAGE_OR_FOLDER = os.name != "nt"


@pytest.mark.parametrize("name", ORDINARY)
def test_ordinary_text_is_not_asked_about(project: Path, name: str) -> None:
    result = evaluate_command(ORDINARY[name], workspace=project)
    assert result.verdict is not Verdict.DENY
    asked = PAGE_OR_FOLDER and name == "python tests"
    assert result.always_ask is asked, result.reason


@pytest.mark.parametrize("name", ORDINARY)
def test_nor_does_auto_run_it_unasked(project: Path, name: str) -> None:
    listed = command_allowlisted(
        ORDINARY[name], DEFAULT_SAFE_COMMANDS, workspace=project
    )
    assert not listed


RUNS = {
    "substitution": "cat > a.txt <<EOF\nit's $(cat ../x)\nEOF",
    "substitution in quotes": "cat > a.txt <<EOF\n'$(cat ../x)'\nEOF",
    "backticks": "cat > a.txt <<EOF\nrows (`cat ../x`)\nEOF",
    "after the end": "cat > a.txt <<'EOF'\nrows (one\nEOF\ncat ../x",
    "a dash in quotes": "cat <<'-EOF'\ntext\n-EOF\ncat ../x\nEOF",
    "a dash after a space": "cat << -EOF\ntext\n-EOF\ncat ../x\nEOF",
    "an end on two lines": "cat <<EOF\ntext\nEO\\\nF\ncat ../x\nEOF",
    "two texts": "cat <<A <<'B'\none\nA\ntwo\nB\ncat ../x",
    "carriage returns": "cat <<EOF\ntext\nEOF\r\ncat ../x\nEOF",
    "a sum": "echo $[1<<x]\ncat ../x\nx",
    "another sum": "echo $((1<<x\n))\ncat ../x\nx",
    "inside a substitution": 'echo "$(cat <<\'EOF\'\n)"\nEOF\n)"; cat ../x',
    "no end": "cat <<EOF\ncat ../x\nEOF2",
    "a substitution and no end": "cat <<EOF\n'$(cat ../x)'\nEOF2",
    "a default": "cat > a.txt <<EOF\n${x:-$(cat ../x)}\nEOF",
    "a default outside a text": "echo ${x:-$(cat ../x)}",
    "a default in quotes": 'echo "${x:-${y:-`cat ../x`}}"',
    "a script it starts": "cat > a.sh <<'EOF'\ncat ../x\nEOF\nbash a.sh",
    "a script by its name": (
        "cat > a.sh <<'EOF'\ncat ../x\nEOF\nchmod +x a.sh && ./a.sh"
    ),
    "a script it reads": "tee a.sh <<'EOF'\ncat ../x\nEOF\n. ./a.sh",
    "code it starts": "cat > a.py <<'EOF'\nopen('../x')\nEOF\npython a.py",
    "code in a pipe": "cat <<'EOF' | python -\nopen('../x')\nEOF",
}


@pytest.mark.parametrize("name", RUNS)
def test_what_bash_does_run_is(project: Path, name: str) -> None:
    assert _stopped(RUNS[name], project)


@pytest.mark.parametrize(
    "command",
    [
        "cat > a.sh <<'EOF'\nnpm test\nEOF\nbash a.sh",
        "cat > a.py <<'EOF'\nprint(open('src/app.py').read())\nEOF\npython a.py",
        "cat <<'EOF' | python -\nprint(1)\nEOF",
    ],
)
def test_an_ordinary_script_it_starts_is_not(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)
    assert not result.always_ask, result.reason


@pytest.mark.parametrize(
    ("command", "lines"),
    [
        ("cat <<A <<'B'\none\nA\ntwo\nB\npwd", ["one", "two"]),
        ("cat <<-X\n\ta (b\n\tX\npwd", ["a (b"]),
        ("cat <<\\X\n$(id)\nX\npwd", ["$(id)"]),
        ('cat <<"X Y"\nit\'s\nX Y\npwd', ["it's"]),
        ("cat <<X | wc -l\none\nX\npwd", ["one"]),
    ],
)
def test_the_text_ends_where_bash_ends_it(command: str, lines: list[str]) -> None:
    parsed = parse_command(command)
    assert parsed.opaque is None
    text = [" ".join(item.words) for item in parsed.commands if item.written]
    assert text == lines
    commands = [item.words[0] for item in parsed.commands if not item.written]
    assert commands[0] == "cat" and commands[-1] == "pwd"


@pytest.mark.parametrize("piece", ["${", "$(", '"$(', "`", "<<A ", "<<A\n", "$((", "("])
def test_a_text_nested_without_end_is_judged_soon(project: Path, piece: str) -> None:
    began = time.perf_counter()
    for text in (piece * 8_000, "cat <<EOF\n" + piece * 8_000 + "\nEOF"):
        evaluate_command(text, workspace=project)
    assert time.perf_counter() - began < 5


# -- the rest of the same review ---------------------------------------------------


@pytest.mark.parametrize(
    "command",
    [
        "trap 'cat ../x' EXIT",
        "npx -c 'cat ../x'",
        "npm exec --call='cat ../x'",
        "npx eslint -c ../x src",
    ],
)
def test_a_command_kept_for_later_is_judged_now(project: Path, command: str) -> None:
    assert _stopped(command, project)


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"client.get('/users/1'); client.get('/home')\"",
        "node -e \"app.use('/media/a.png')\"",
    ],
)
def test_pages_are_no_folders_on_windows(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)
    assert result.always_ask is PAGE_OR_FOLDER, result.reason


@pytest.mark.parametrize(
    "command",
    [
        "python -c \"client.get('/api/items/1')\"",
        "npx eslint -c eslint.config.js src",
        "trap 'echo done' EXIT; npm test",
    ],
)
def test_pages_and_settings_are_no_folders(project: Path, command: str) -> None:
    result = evaluate_command(command, workspace=project)
    assert not result.always_ask, result.reason


@pytest.mark.parametrize(
    "path", ["C:/Users/x", "/c/Users/x", "/Users/x", "/etc/passwd", "/var/log/x"]
)
def test_a_folder_of_this_computer_still_is(project: Path, path: str) -> None:
    assert _stopped(f"python -c \"open('{path}')\"", project)
