"""Command output arrives in pieces; what is shown must not depend on where they end.

A piece could end between ``\\r`` and ``\\n``, inside a colour code, or in the middle
of a character. The line was then lost, the code left in the text, or the character
shown as two unreadable ones.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.sandbox import docker_sandbox
from app.sandbox.jail import JailError, resolve_in_jail
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.process import scrubbed_environment
from app.sandbox.pty_process import TerminalText, strip_terminal_codes

RAW = "\x1b[32mok\x1b[0m first\r\n\x1b]0;a title\x07second\r\n\x1b[1mlast\x1b[0m"
PLAIN = "ok first\nsecond\nlast"


def _read(pieces: list[str]) -> str:
    text = TerminalText()
    return "".join([*(text.feed(piece) for piece in pieces), text.rest()])


def test_terminal_text_reads_the_same_wherever_it_is_cut() -> None:
    assert strip_terminal_codes(RAW) == PLAIN
    for cut in range(len(RAW) + 1):
        assert _read([RAW[:cut], RAW[cut:]]) == PLAIN, cut
    assert _read(list(RAW)) == PLAIN


def test_a_line_whose_ending_arrives_late_is_kept() -> None:
    assert _read(["hello\r", "\n"]) == "hello\n"
    assert _read(["\x1b[3", "1mred\x1b[", "0m\n"]) == "red\n"
    assert _read(["done\r"]) == "done"
    # A progress line still shows its last redraw only.
    assert _read(["10%\r50%\r", "100%\r\n"]) == "100%\n"


def test_an_escape_that_never_ends_does_not_hold_the_output_back() -> None:
    text = TerminalText()

    shown = text.feed("\x1b]" + "x" * 10_000)

    assert "x" * 5_000 in shown


async def test_a_character_split_between_two_reads_stays_whole(tmp_path: Path) -> None:
    script = tmp_path / "say.py"
    script.write_text(
        "import sys\nsys.stdout.buffer.write(b'x' + 'é'.encode() * 40000)\n",
        encoding="utf-8",
    )
    python = sys.executable.replace("\\", "/")

    chunks = [
        chunk.text
        async for chunk in LocalSandbox(tmp_path).stream(f'"{python}" say.py')
        if chunk.stream == "stdout"
    ]

    assert "".join(chunks) == "x" + "é" * 40_000


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PGPASSWORD", "x"),
        ("MYSQL_PWD", "x"),
        ("SSHPASS", "x"),
        ("NGROK_AUTHTOKEN", "x"),
        ("OPENAI_API_KEYS", "x"),
        ("APP_SECRETS", "x"),
        ("AZURE_STORAGE_CONNECTION_STRING", "x"),
        ("SESSION_JWT", "x"),
        ("PIP_INDEX_URL", "https://me:pass@pypi.example/simple"),
        ("POSTGRES_URL", "postgres://app:pass@db.example/app"),
    ],
)
def test_more_spellings_of_a_secret_stay_out_of_commands(name: str, value: str) -> None:
    assert scrubbed_environment({name: value, "PATH": "bin"}) == {"PATH": "bin"}


def test_ordinary_variables_are_not_taken_for_secrets() -> None:
    ordinary = {
        "PATH": "bin",
        "PWD": "/work",
        "OLDPWD": "/",
        "KEYBOARD_LAYOUT": "de",
        "TOKENIZERS_PARALLELISM": "false",
        "PATHEXT": ".EXE",
        "MONKEYS": "3",
        "PIP_INDEX_URL": "https://pypi.example/simple",
        "GIT_SSH_URL": "ssh://git@host.example/repo",
        "NODE_OPTIONS": "--max-old-space-size=4096",
    }

    assert scrubbed_environment(ordinary) == ordinary


def test_starting_docker_after_being_asked_to_works_soon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = [1_000.0]
    running = [False]
    monkeypatch.setattr(docker_sandbox.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(docker_sandbox, "_probe_docker", lambda: running[0])
    monkeypatch.setattr(docker_sandbox, "_probe_cache", None)

    assert docker_sandbox.docker_available() is False
    running[0] = True
    clock[0] += 10
    docker_sandbox.look_again_if_down()

    assert docker_sandbox.docker_available() is True


def test_a_path_with_a_null_character_is_refused_by_the_jail(tmp_path: Path) -> None:
    with pytest.raises(JailError):
        resolve_in_jail(tmp_path, "notes\0.txt")
