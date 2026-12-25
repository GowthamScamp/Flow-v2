"""Keep the values in a project's own secret files out of what the model reads.

Asking before a command that would print ``.env`` cannot cover a program that prints
one of its values: a test that logs its settings, ``python -c`` with any code in it.
So the output of commands and of git is searched for the exact values in the
workspace's secret files, and each one found is replaced before it goes any further.

Only values that look like secrets by the name they are given count, and only long
ones: ``PORT=3000`` would take 3000 out of every output. The values are never logged,
nor kept longer than it takes to look.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from pathlib import Path

from ...audit import hide_forms, secret_forms
from .secret_reads import secret_files

HIDDEN_NOTE = (
    "[Values from this project's secret files are shown as [secret]. To see one, "
    "read its file with read_file, which asks the user.]"
)
_SHORTEST = 8
_MAX_FILE_BYTES = 256_000
_MAX_FILES = 50

_NAME = re.compile(
    r"key(?!board|frame|space|word)|token(?!iz)|secret|passw|pwd|passphrase"
    r"|credential|auth(?!or)|private|cookie|session"
    r"|salt|signature|webhook|dsn|connection_?string|jwt|(?:^|[_.-])pat$",
    re.IGNORECASE,
)
#: What such a name can also end in, when it says something about the secret.
_ABOUT = re.compile(
    r"(?:algorithm|algo|audience|dir|domain|email|enabled|endpoint|expir\w*|expires_in"
    r"|file|header|host|id|issuer|length|lifetime|method|mode|name|path|port|prefix"
    r"|provider|region|scopes?|size|timeout|ttl|type|uri|url|user|username|version)$",
    re.IGNORECASE,
)
_LINE = re.compile(
    r"""^\s*(?:export\s+|set\s+|-\s+)?["']?([^\s"'=:]+(?:[:/][^\s"'=]*?)?)["']?"""
    r"""\s*(?:=|:\s|:(?=["'\s])|:$)\s*(.*?)\s*,?\s*$"""
)
#: The same, read in one go: some files are one line of tens of thousands of letters.
_LONG_LINE = 8_192
_START_OF_LINE = re.compile(r"""\s*["']?([\w.-]{1,100})["']?\s*[=:]\s*(.*)""")
#: The same in the middle of a line of JSON.
_IN_JSON = re.compile(r"""["']([\w.-]+)["']\s*:\s*["']([^"']+)["']""")
#: The password in an address: ``postgres://user:password@host``.
_IN_ADDRESS = re.compile(r"://[^/\s:@]*:([^@\s/]+)@")
_NETRC = re.compile(r"\bpassword\s+(\S+)")
#: Words a sample or a local setting has in that place. Hiding them would take them
#: out of everything else that is printed.
_NO_SECRET = frozenset(
    {
        "changeme",
        "database",
        "development",
        "disabled",
        "localhost",
        "optional",
        "password",
        "postgres",
        "production",
        "required",
        "undefined",
        "username",
        "your-api-key",
        "your_api_key",
    }
)


def _plain(value: str) -> str:
    """A setting's value without its quotes, or the note after it."""

    if value[:1] in "\"'" and value[:1]:
        end = value.find(value[0], 1)
        if end > 0:
            return value[1:end]
    return re.split(r"\s+#", value, maxsplit=1)[0].strip()


#: These names say outright that the value is the secret. ``CACHE_KEY`` and
#: ``SESSION_DRIVER`` do not.
_SAYS_SO = re.compile(
    r"passw|pwd|passphrase|secret|token(?!iz)|credential|webhook|dsn|jwt"
    r"|connection_?string|(?:api|access|private|encryption|signing|master)[_-]?key"
    r"|(?:^|[_.-])pat$",
    re.IGNORECASE,
)
#: Words, one after another: ``my-project``, ``django.contrib.auth``, ``storage/keys``.
_ONLY_WORDS = re.compile(r"[A-Za-z]+(?:[-_ .:/\\]+[A-Za-z]+)*[/\\]?")
_LONG_ENOUGH = 16


def _could_be_anything(value: str) -> bool:
    """Whether a value under a name that may mean something else is an ordinary one.
    Hidden, it would go from every path and message that has it."""

    if value.isdecimal():
        return True
    if not _ONLY_WORDS.fullmatch(value):
        return False
    return len(value) < _LONG_ENOUGH or bool(re.search(r"[./\\ ]", value))


def _counts(value: str) -> bool:
    return (
        len(value) >= _SHORTEST
        and value.lower() not in _NO_SECRET
        and not re.fullmatch(r"[*xX.\-_<>]+|<[^>]*>|\$\{?\w+\}?", value)
    )


def _is_secret_name(name: str) -> bool:
    # A webhook's address is the secret itself.
    return bool(_NAME.search(name)) and (
        not _ABOUT.search(name) or "webhook" in name.lower()
    )


def values_in(name: str, text: str) -> list[str]:
    """The values in one secret file that must not be shown."""

    found: list[str] = []
    last = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
    in_key = False
    if last.endswith(".key") and re.fullmatch(r"\S{8,4096}", text.strip()):
        found.append(text.strip())  # Nothing but the key, as Rails keeps its own.
    for line in text.splitlines():
        found += _IN_ADDRESS.findall(line)
        if line.startswith("-----"):
            in_key = line.startswith("-----BEGIN") and "CERTIFICATE" not in line
            continue
        if in_key:
            # The lines of a private key, each long enough to be told from a word.
            if len(line.strip()) >= 32:
                found.append(line.strip())
            continue
        if last == ".netrc":
            found += _NETRC.findall(line)
        elif last in {".pgpass", ".htpasswd"} and not line.startswith("#"):
            found.append(line.rsplit(":", 1)[-1].strip())
        settings = _IN_JSON.findall(line)
        setting = (_LINE if len(line) < _LONG_LINE else _START_OF_LINE).match(line)
        if setting is not None:
            settings.append((setting[1], _plain(setting[2])))
        found += [
            value
            for key, value in settings
            if _is_secret_name(key)
            and (_SAYS_SO.search(key) or not _could_be_anything(value))
        ]
    return [value for value in found if _counts(value)]


def _secret_values(workspace: Path) -> list[str]:
    values: list[str] = []
    for name in secret_files(workspace)[:_MAX_FILES]:
        try:
            with (workspace / name).open("rb") as file:
                data = file.read(_MAX_FILE_BYTES)
        except OSError:
            continue
        if b"\0" not in data:
            values += values_in(name, data.decode("utf-8", errors="replace"))
    return values


async def hidden_forms(workspace: Path | str | None) -> tuple[str, ...]:
    """What to take out of a command's output, in every way it may be printed."""

    if not workspace:
        return ()
    return secret_forms(await asyncio.to_thread(_secret_values, Path(workspace)))


class HidingStream:
    """Takes them out of output that comes in pieces, a value cut in two included.

    Of each piece only an end that could be the start of a value is kept back, so
    ordinary output is shown as it comes."""

    def __init__(self, forms: Sequence[str]) -> None:
        self._forms = forms
        self._starts = frozenset(form[0] for form in forms)
        self._longest = max(map(len, forms), default=0)
        self._kept = ""
        self.found = False

    def take(self, piece: str) -> str:
        text = self._kept + piece
        cut = len(text)
        for at in range(max(0, len(text) - self._longest + 1), len(text)):
            if text[at] in self._starts:
                end = text[at:]
                if any(form.startswith(end) for form in self._forms):
                    cut = at
                    break
        self._kept = text[cut:]
        return self._hidden(text[:cut])

    def rest(self) -> str:
        """What was kept back, once nothing more comes."""

        text, self._kept = self._kept, ""
        return self._hidden(text)

    def _hidden(self, text: str) -> str:
        shown = hide_forms(text, self._forms)
        self.found = self.found or shown != text
        return shown


async def hide_secret_values(text: str, workspace: Path | str | None) -> str:
    """``text`` without those values, and with a line that says so."""

    if not text:
        return text
    shown = hide_forms(text, await hidden_forms(workspace))
    return text if shown == text else f"{shown.rstrip()}\n{HIDDEN_NOTE}"


__all__ = [
    "HIDDEN_NOTE",
    "HidingStream",
    "hidden_forms",
    "hide_secret_values",
    "values_in",
]
