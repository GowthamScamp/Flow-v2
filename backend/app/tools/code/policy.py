"""Central command policy shared by every shell-executing tool.

The policy is deliberately conservative. Catastrophic commands are denied,
destructive or opaque commands require approval, and likely network commands
are identified so callers can request a separate one-shot egress approval.
Docker remains the isolation boundary; this module is the human policy layer.
"""

from __future__ import annotations

import os
import posixpath
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path, PurePosixPath

from ...sandbox.jail import _real
from ...sandbox.protected import ask_before_write, is_secret_path
from .secret_reads import (
    PRINTS,
    changes_in_place,
    files_git_shows,
    files_named,
    is_short_name,
    printed_secret,
    spellings,
    words_judged_as_paths,
)
from .shell_folders import GOES, program_of, where_each_runs
from .shell_parse import ParsedCommand, SimpleCommand, parse_command
from .shell_reading import (
    code_in,
    commands_as_code,
    is_decided_elsewhere,
    read_command,
    starts_the_unknown,
)
from .system_changes import changes_the_system, reaches_the_network


class Verdict(Enum):
    ALLOW = "allow"
    NEEDS_APPROVAL = "needs_approval"
    DENY = "deny"


@dataclass(frozen=True)
class PolicyResult:
    verdict: Verdict
    reason: str
    #: Asked about in every mode, Full auto included.
    always_ask: bool = False


# Windows commands and switches are case-insensitive, so all platforms use the
# same case-insensitive rules. DOTALL prevents a newline from hiding a payload.
_I = re.IGNORECASE | re.DOTALL

#: ``git`` with whatever comes before its subcommand: ``git.exe -C web push`` and
#: ``git -c user.name=x reset`` are a push and a reset. Each option is matched one
#: way only, and only so many of them, so a long line cannot make this slow.
_VALUE = r"(?:[^\s\"']|\"[^\"]*\"|'[^']*')+"
_GIT = (
    r"\bgit(?:\.exe)?(?:\s+(?:-c\s+"
    + _VALUE
    + r"|--(?:git-dir|work-tree|namespace|config-env|attr-source)\s+(?!-)"
    + _VALUE
    + r"|--[a-z][\w-]*(?:=\S*)?|-p)){0,8}\s+"
)
#: Switches between a program and what it is told to do: ``npm --prefix web ci``.
_SWITCHES = (
    r"(?:\s+(?:(?:--(?:prefix|cwd|dir|filter|workspace)|-[cw])\s+(?!-)"
    + _VALUE
    + r"|-[\w-]+(?:=\S+)?)){0,8}"
)
#: Package managers fetching something, however it is said.
_FETCHES_PACKAGES = (
    r"\b(?:pip3?|npm|pnpm|yarn|bun|cargo|go)" + _SWITCHES + r"\s+"
    r"(?:install|add|download|get|ci|i|update|upgrade|exec|dlx|create)\b"
    r"|\buv\s+(?:add|sync|lock|tool\s+install|pip\s+(?:install|sync|download))\b"
    r"|\b(?:poetry|pdm|pipenv|pipx|gem|composer|conda|mamba|brew|apt|apt-get|dnf|yum"
    r"|apk)" + _SWITCHES + r"\s+(?:add|install|sync|lock|update|upgrade|require)\b"
    r"|\bdotnet\s+(?:add|restore|tool\s+install)\b"
    # Told not to install anything, npx only starts what the project has.
    r"|\bnpx\b(?!\s+--no(?:-install)?(?:\s|$))|\b(?:bunx|uvx|winget|choco)\b"
)

_DENY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\brm\s+(-[a-z]*\s+)*(-rf|-fr|-r\s+-f)\s+/(\s|$)", _I),
        "recursive delete of the filesystem root",
    ),
    (
        re.compile(r"\brm\s+-rf\s+~(/|\s|$)", _I),
        "recursive delete of the home directory",
    ),
    (re.compile(r":\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:", _I), "fork bomb"),
    (re.compile(r"\bmkfs(\.\w+)?\b", _I), "filesystem format"),
    (
        re.compile(r"\bdd\b.*\bof=/dev/(sd|nvme|hd|disk)", _I),
        "raw write to a block device",
    ),
    (re.compile(r"\b(shutdown|reboot|halt|poweroff)\b", _I), "host power control"),
    (re.compile(r">\s*/dev/(sd|nvme|hd)\w*", _I), "redirect over a block device"),
    (
        re.compile(r"\bchmod\s+-R\s+0*000\s+/", _I),
        "stripping all permissions from root",
    ),
    (
        re.compile(r"\b(format-volume|clear-disk|initialize-disk)\b", _I),
        "Windows disk destruction",
    ),
    (
        re.compile(r"\b(stop-computer|restart-computer)\b", _I),
        "Windows host power control",
    ),
    (
        re.compile(
            r"\b(remove-item|del|erase|rd|rmdir)\b[^\r\n]*"
            r"(?:-recurse|-r\b|/s\b)[^\r\n]*"
            r"(?:[a-z]:[\\/](?:\s|['\"]?$)|\\\\[^\\\s]+\\[^\\\s]+(?:\s|['\"]?$))",
            _I,
        ),
        "recursive deletion of a Windows drive/share root",
    ),
    (
        re.compile(
            r"\bremove-item\b[^\r\n]*(?:-recurse|-r\b)[^\r\n]*"
            r"\$env:(?:userprofile|systemroot)\b",
            _I,
        ),
        "recursive deletion of a protected Windows directory",
    ),
    (
        re.compile(r"\b(diskpart|fdisk|sfdisk|parted|gdisk|wipefs)\b", _I),
        "disk partitioning",
    ),
    (re.compile(r"\bformat(?:\.com)?\s+[a-z]:", _I), "formatting a drive"),
    (re.compile(r"\b(bcdedit|bootrec)\b", _I), "boot configuration"),
    (
        re.compile(r"\bvssadmin\b[^\r\n]*\bdelete\b|\bwbadmin\b[^\r\n]*\bdelete\b", _I),
        "deleting backups or shadow copies",
    ),
    (re.compile(r"\bcipher\b[^\r\n]*\s/w\b", _I), "wiping free disk space"),
    (
        re.compile(
            r"\breg(?:\.exe)?\s+delete\b"
            r"|\bremove-item(?:property)?\b[^\r\n]*\b(?:hklm|hkcu|hkcr|hku|hkcc):",
            _I,
        ),
        "deleting Windows registry keys",
    ),
    (
        re.compile(
            r"\bcmdkey\b|\bvaultcmd\b"
            r"|\bsecurity\s+(?:find-(?:generic|internet)-password|dump-keychain|"
            r"delete-(?:generic|internet)-password|export)\b"
            r"|\bsecret-tool\b",
            _I,
        ),
        "reading or changing the system credential store",
    ),
    (
        re.compile(
            r"\b(?:curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm)\b.*"
            r"\|\s*(?:sh|bash|zsh|powershell|pwsh|iex|invoke-expression|python3?)\b",
            _I,
        ),
        "running a download directly in a shell",
    ),
    (
        re.compile(
            r"\b(?:iex|invoke-expression)\b[^\r\n]{0,300}(?:\.download(?:string|data)\b"
            r"|\b(?:invoke-webrequest|iwr|invoke-restmethod|irm|curl|wget)\b)"
            r"|\b(?:sh|bash|zsh|python3?)\s+(?:-c\s+)?[\"']?(?:<\(|\$\()\s*(?:curl|wget)\b",
            _I,
        ),
        "running a download directly in a shell",
    ),
    (
        # Recursive deletes that climb out of the workspace or start at home.
        re.compile(
            r"\brm\s+(?:-[a-z]*\s+)*-[a-z]*r[a-z]*\s+(?:[^\r\n]*\s)?(?:\.\.(?:[\\/]|\s|$)|~)",
            _I,
        ),
        "recursive delete outside the workspace",
    ),
    (
        re.compile(
            r"\b(?:remove-item|rd|rmdir|del)\b[^\r\n]*(?:-recurse|-r\b|/s\b)"
            r"[^\r\n]*(?:\.\.(?:[\\/]|\s|['\"]|$)|\$home\b|~[\\/])",
            _I,
        ),
        "recursive delete outside the workspace",
    ),
]

_DESTRUCTIVE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\brm\s+(-[a-z]*\s+)*", _I), "deletes files"),
    (re.compile(r"\brmdir\b", _I), "removes a directory"),
    (
        re.compile(r"\b(remove-item|del|erase|clear-content)\b", _I),
        "deletes Windows files/content",
    ),
    (re.compile(r"\b(move-item|rename-item)\b", _I), "moves/renames Windows files"),
    (re.compile(_GIT + r"push\b", _I), "pushes to a remote"),
    (
        re.compile(_GIT + r"reset\b[^\r\n;&|]{0,200}\s--hard\b", _I),
        "discards local changes",
    ),
    (re.compile(_GIT + r"clean\b", _I), "deletes untracked files"),
    (
        re.compile(
            _GIT + r"(?:checkout\b[^\r\n;&|]{0,200}\s(?:--\s|\.(?:\s|$)|-f\b|--force\b)"
            # A commit and then a file: ``git checkout HEAD src/app.py``.
            r"|checkout[ \t]+[^\s;&|<>-][^\s;&|<>]*[ \t]+(?!\d?>)[^\s;&|<>#-]"
            r"|switch\b[^\r\n;&|]{0,200}\s(?:-f\b|--force\b|--discard-changes\b)"
            # Taking a file back out of the index loses nothing by itself.
            r"|restore\b(?:(?![^\r\n;&|]{0,200}\s--staged\b)"
            r"|[^\r\n;&|]{0,200}\s(?:--worktree|-[a-z]*w[a-z]*)\b))",
            _I,
        ),
        "discards changes to files",
    ),
    (
        re.compile(
            _GIT + r"(?:stash\s+(?:drop|clear)\b|branch\s+(?:-d|--delete)\b"
            r"|worktree\s+remove\b[^\r\n;&|]{0,200}\s(?:-f|--force)\b"
            r"|update-ref\b[^\r\n;&|]{0,200}\s(?:-d|--stdin)\b"
            r"|reflog\s+(?:expire|delete)\b|filter-branch\b)",
            _I,
        ),
        "deletes stashed work, a branch or history",
    ),
    (re.compile(r"\bdd\b", _I), "raw disk write"),
    (
        re.compile(r"\bfind\b[^\r\n]*\s-(?:delete|exec|execdir|ok|okdir)\b", _I),
        "find can delete files or run anything",
    ),
    (re.compile(r"\b(?:shred|truncate)\b", _I), "destroys file contents"),
    (re.compile(r"\bmv\b", _I), "moves/overwrites files"),
    (re.compile(r"\b(npm|pnpm|yarn)\s+publish\b", _I), "publishes a package"),
    (
        re.compile(r"\b(?:pip3?|python\s+-m\s+pip)\s+[^;&|]{0,200}\buninstall\b", _I),
        "uninstalls packages",
    ),
    (re.compile(r"\b(sudo|runas)\b", _I), "runs with elevated privileges"),
    (
        re.compile(
            r"\b(?:powershell|pwsh)(?:\.exe)?\b[^\r\n]*"
            r"(?:-enc|-encodedcommand)\b",
            _I,
        ),
        "runs opaque encoded PowerShell",
    ),
]

_NETWORK_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(curl|wget|invoke-webrequest|iwr|invoke-restmethod|irm)\b", _I),
    re.compile(r"\b(ssh|scp|sftp|ftp|telnet)\b", _I),
    re.compile(
        _GIT + r"(?:clone|fetch|pull|ls-remote|submodule\s+(?:add|update))\b", _I
    ),
    re.compile(_FETCHES_PACKAGES, _I),
    re.compile(r"\bdocker\s+(pull|login|push)\b", _I),
    re.compile(
        r"\b(?:bitsadmin|start-bitstransfer)\b|\bcertutil\b[^\r\n]*-urlcache\b"
        r"|\.download(?:string|file|data)\b",
        _I,
    ),
]

_PACKAGE_INSTALL_PATTERN = re.compile(_FETCHES_PACKAGES, _I)
_GIT_REMOTE_PATTERN = re.compile(
    _GIT + r"(?:clone|fetch|pull|push|ls-remote|submodule\s+(?:add|update))\b", _I
)
_GIT_WRITE_PATTERN = re.compile(
    _GIT + r"(?:add|commit|checkout|switch|reset|clean|merge|rebase|"
    r"cherry-pick|revert|restore|tag|stash|rm|mv)\b",
    _I,
)
_FILESYSTEM_DELETE_PATTERN = re.compile(
    r"\b(?:rm|rmdir|remove-item|del|erase|clear-content|move-item|"
    r"rename-item|mv)\b",
    _I,
)


#: What Auto mode runs without asking: test runners, formatters, linters, and what
#: only reads. Each is a prefix of whole words, and is checked with every part of the
#: command by ``command_allowlisted``. Running a project's tests runs its code; that
#: is the point of them, and why this is not a claim of isolation.
READ_ONLY_COMMANDS: tuple[str, ...] = (
    "git blame",
    "git branch --list",
    "git branch --show-current",
    "git describe",
    "git diff",
    "git log",
    "git ls-files",
    "git remote -v",
    "git rev-parse",
    "git show",
    "git status",
    "cat",
    "cd",
    "diff",
    "echo",
    "grep",
    "head",
    "ls",
    "node --version",
    "npm --version",
    "pwd",
    "python --version",
    "rg",
    "tail",
    "wc",
)

DEFAULT_SAFE_COMMANDS: tuple[str, ...] = (
    *READ_ONLY_COMMANDS,
    "cargo check",
    "cargo clippy",
    "cargo fmt",
    "cargo test",
    "go build",
    "go test",
    "go vet",
    "gofmt",
    "jest",
    "make check",
    "make lint",
    "make test",
    "node --test",
    "npm run check",
    "npm run format",
    "npm run lint",
    "npm run test",
    "npm run typecheck",
    "npm test",
    "npx eslint",
    "npx jest",
    "npx prettier",
    "npx tsc",
    "npx vitest",
    "pnpm test",
    "yarn test",
    "pytest",
    "python -m black",
    "python -m isort",
    "python -m mypy",
    "python -m pytest",
    "python -m ruff",
    "python -m unittest",
    "python3 -m pytest",
    "black",
    "eslint",
    "flake8",
    "isort",
    "mypy",
    "prettier",
    "pylint",
    "ruff",
    "tsc",
    "vitest",
)

#: Setting these in front of a listed command changes nothing that matters. PATH or
#: LD_PRELOAD would decide which code runs.
_SAFE_ENV = frozenset(
    {"CI", "DEBUG", "FORCE_COLOR", "NODE_ENV", "NO_COLOR", "PYTHONPATH", "TZ"}
)
_ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=")
#: A program named by its place in the project's own environment.
_ENV_PROGRAM = re.compile(
    r"^(?:\./)?(?:\.?venv|env)/(?:scripts|bin)/([\w.-]+?)(?:\.exe)?$"
    r"|^(?:\./)?node_modules/\.bin/([\w.-]+?)(?:\.cmd)?$",
    re.IGNORECASE,
)
#: Git takes the start of a long option for all of it.
_GIT_RISKY_FLAGS = ("--out", "--ext-", "--exec", "--upload")
#: With more words after it this is another command: ``git remote -v remove origin``.
_NOTHING_MORE = ["git", "remote", "-v"]

#: Writing here reaches no file anyone keeps.
_NOWHERE = frozenset(
    {"/dev/null", "/dev/stderr", "/dev/stdin", "/dev/stdout", "nul", "$null"}
)
_DRIVE = re.compile(r"^[a-z]:(?:/|$)", re.IGNORECASE)
#: ``C:..\\notes.txt`` is a path from the folder the command runs in, for all its
#: drive letter.
_FROM_HERE_ON_DRIVE = re.compile(r"^[a-z]:(?=\.\.?(?:/|$))", re.IGNORECASE)
_GIT_BASH_DRIVE = re.compile(r"^/([a-z])(/.*)?$", re.IGNORECASE)
_WRITES = frozenset({">", ">>", ">|", "&>", "&>>"})
_VCS_PARTS = frozenset({".git", ".hg", ".svn"})


def _inside_workspace(absolute: str, workspace: Path | None) -> bool:
    if workspace is None:
        return False
    drive = _GIT_BASH_DRIVE.match(absolute)
    if drive:
        absolute = f"{drive.group(1)}:{drive.group(2) or '/'}"
    target = posixpath.normpath(absolute).casefold()
    root = _real(workspace).as_posix().casefold()
    return target == root or target.startswith(root + "/")


def _escapes(word: str, *, depth: int = 0, workspace: Path | None = None) -> bool:
    """Whether a path leaves the workspace, from ``depth`` folders down inside it."""

    text = word.strip().replace("\\", "/")
    lowered = text.lower()
    if lowered in _NOWHERE or lowered == "/tmp" or lowered.startswith("/tmp/"):
        return False
    if text.startswith("~"):
        return True
    if text.startswith("/") or _DRIVE.match(text):
        return not _inside_workspace(text, workspace)
    text = _FROM_HERE_ON_DRIVE.sub("", text)
    for part in text.split("/"):
        if part == "..":
            depth -= 1
            if depth < 0:
                return True
        elif part not in {"", "."}:
            depth += 1
    return False


def _escapes_from(
    word: str, folders: Sequence[str], workspace: Path | None = None
) -> bool:
    """Whether a path leaves the workspace from any folder its command may run in."""

    return any(
        _escapes(word, depth=len(PurePosixPath(folder).parts), workspace=workspace)
        for folder in folders
    )


def _paths_in(words: Sequence[str]) -> Iterator[str]:
    """The arguments that could name a path: bare words and ``--flag=value``."""

    for word in words:
        if not word.startswith("-"):
            yield word
        elif "=" in word:
            yield word.split("=", 1)[1]


def _spelled_out(parsed: ParsedCommand, *, text_too: bool = True) -> list[str]:
    """Each command from its program on, as the shell starts it, quotes gone and
    without the folder the program is in: ``"git" push``, ``git "push"`` and
    ``"C:/Program Files/Git/cmd/git.exe" push`` are all a push. ``text_too``: with the
    lines of a here-document that only goes into a file."""

    lines: list[str] = []
    for item in parsed.commands:
        program, words = program_of(item)
        if program and (text_too or not item.written):
            lines.append(" ".join((program, *words)))
    return lines


def _found(pattern: re.Pattern[str], text: str, lines: Sequence[str]) -> bool:
    """Whether a rule is about this command: anywhere in it as written, or as one
    of the programs it starts. Not anywhere in ``lines``: ``grep "rm" src`` only
    looks for the word."""

    return pattern.search(text) is not None or any(map(pattern.match, lines))


def _parts(path: str) -> set[str]:
    return {
        part.rstrip(" .").lower() for part in path.replace("\\", "/").split("/") if part
    }


def _refused_redirect(parsed: ParsedCommand, workspace: Path | None) -> str | None:
    """Why a command's redirects cannot run at all, or None."""

    for item in parsed.commands:
        for operator, target in item.redirects:
            if operator not in _WRITES or "$" in target.replace("$null", ""):
                continue
            if _VCS_PARTS.intersection(_parts(target)):
                return "writes into version control's own files"
            if _escapes(target, workspace=workspace):
                return "writes outside the workspace"
    return None


#: The user's home and the system's folders, named through a variable: ``$HOME``,
#: ``${APPDATA}``, ``$env:TEMP``, ``%USERPROFILE%`` and ``!PUBLIC!``.
_HOME_NAMES = (
    r"(?:allusersprofile|appdata|common(?:programfiles|programw6432)|home|homedrive"
    r"|homepath|homeshare|localappdata|logonserver|onedrive\w*|profile|programdata"
    r"|programfiles|programw6432|psmodulepath|public|systemdrive|systemroot|temp|tmp"
    r"|tmpdir|userprofile|windir|xdg_\w+)"
)
_HOME_VARIABLES = re.compile(
    rf"\$(?:env:)?{_HOME_NAMES}\b|\$\{{[#!]?(?:env:)?{_HOME_NAMES}\b"
    rf"|%{_HOME_NAMES}(?:\(x86\))?(?::[^%]*)?%|!{_HOME_NAMES}(?::[^!]*)?!"
    # What .NET, and Windows' own names for its folders, say instead.
    r"|\[(?:system\.)?environment\]::|\bshell:\w",
    re.IGNORECASE,
)
#: An option with its value on it: ``-C../other``, ``-o$HOME/x``.
_ATTACHED = re.compile(
    r"^-[A-Za-z]((?:~|\.\.(?:[\\/]|$)|[A-Za-z]:[\\/]|\$|%).*)$", re.DOTALL
)
#: What they are given is gone, or somewhere else, afterwards.
_DELETES = frozenset(
    {
        "clear-content",
        "del",
        "erase",
        "rd",
        "remove-item",
        "ri",
        "rimraf",
        "rm",
        "rmdir",
        "shred",
        "truncate",
        "unlink",
    }
)
_MOVES = frozenset(
    {
        "copy",
        "copy-item",
        "cp",
        "cpi",
        "dd",
        "install",
        "ln",
        "mi",
        "mklink",
        "move",
        "move-item",
        "mv",
        "ren",
        "rename",
        "rename-item",
        "rni",
        "robocopy",
        "xcopy",
    }
)
_WRITERS = frozenset(
    {"ac", "add-content", "new-item", "ni", "out-file", "set-content", "tee"}
)
_RUNS_A_SCRIPT = frozenset({".", "bash", "ksh", "sh", "source", "zsh"})
#: Taken for a loss only as the program a command starts: these are words too.
_LOSES = frozenset({"mi", "move", "rd", "ren", "ri", "rimraf", "rni", "unlink"})
#: Windows programs whose switches start with a slash: ``dir /s`` names no path.
_SLASH_SWITCHES = frozenset(
    {
        "attrib",
        "choice",
        "cmd",
        "comp",
        "copy",
        "del",
        "dir",
        "erase",
        "fc",
        "find",
        "findstr",
        "icacls",
        "ipconfig",
        "md",
        "mkdir",
        "more",
        "move",
        "netstat",
        "ping",
        "rd",
        "reg",
        "ren",
        "rename",
        "rmdir",
        "robocopy",
        "sc",
        "schtasks",
        "shutdown",
        "sort",
        "start",
        "takeown",
        "taskkill",
        "tasklist",
        "timeout",
        "tree",
        "type",
        "where",
        "xcopy",
    }
)
_SWITCH = re.compile(r"^/[a-z?][a-z0-9?:+-]*$", re.IGNORECASE)


def _names_outside(parsed: ParsedCommand, workspace: Path | None) -> str | None:
    """The first path a command names outside the workspace, or None.

    Arguments, ``--flag=value`` values and redirects count, in every command of
    a pipeline or list, with ``cd`` followed: ``cd .. && type x`` reads a file
    one folder up. ``~``, ``$HOME``, ``%USERPROFILE%`` and the like are outside.
    A program run here still has the user's own rights; this is what keeps the
    agent's commands from reaching beyond the folder without the user's say.
    """

    for item, folders in where_each_runs(parsed, workspace):
        if not item.words or item.written:
            continue
        targets = [target for _, target in item.redirects]
        switches = program_of(item)[0] in _SLASH_SWITCHES
        attached = [found[1] for found in map(_ATTACHED.match, item.words[1:]) if found]
        judged = _paths_in(words_judged_as_paths(item))
        for word in (*judged, *attached, *targets):
            if switches and _SWITCH.match(word):
                continue
            if _HOME_VARIABLES.search(word) or _escapes_from(word, folders, workspace):
                return word
        for code in code_in(item):
            named = _code_names_outside(code, folders, workspace)
            if named:
                return named
    return None


#: Where code finds the user's own folders. A temporary one is anybody's.
_HOME_IN_CODE = re.compile(
    r"\b(?:path\.home|expanduser|expandvars|homedir|dir\.home|expand_path|getpwuid"
    r"|userinfo|getfolderpath|(?:user|site)_(?:data|config|cache)_dir)\b"
    r"|(?:\benviron(?:\.get\s*\(|\s*\[)|\bgetenv\s*\(|\benv(?:\.|\s*\[)|\$env\s*\{)"
    rf"\s*['\"]?(?!te?mp(?:dir)?\b){_HOME_NAMES}\b",
    re.IGNORECASE,
)
_CODE_STRING = re.compile(r"""(["'`])((?:\\.|(?!\1)[^\\\n]){1,400})\1""")
#: What a string starts with when it is a path from the top of a disk, and not a page of
#: a website (``/api/items``) or a label (``x:``). ``/users/1`` is far more often a page
#: than a folder where the folders are on ``C:``.
_TOPS = (
    "bin|boot|etc|mnt|opt|proc|program files|programdata|root|sbin|srv|sys|usr|var"
    "|windows"
) + ("" if os.name == "nt" else "|applications|dev|home|library|media|users|volumes")
_FROM_THE_TOP = re.compile(
    rf"^(?:[a-z]:/|~(?:/|$)|//[\w.?$-]+/|/[c-h]/|(?-i:/Users/)|/(?:{_TOPS})(?:/|$))",
    re.IGNORECASE,
)
_UPWARDS = re.compile(r"(?:^|/)\.\.(?:/|$)")


def _code_names_outside(
    code: str, folders: Sequence[str], workspace: Path | None
) -> str | None:
    """The first path inline code names outside the workspace, or how it finds the
    user's folders: ``python -c "shutil.rmtree('C:/Users')"`` starts only python."""

    home = _HOME_IN_CODE.search(code)
    if home:
        return home[0].strip()
    for _, string in _CODE_STRING.findall(code):
        # As the code reads it: a backslash written twice is one.
        path = re.sub(r"\\+", "/", string).strip()
        if string.startswith("\\\\"):
            path = f"/{path}"
        # ``\\n`` starts a line, not a path.
        top = _FROM_THE_TOP.match(path) and not re.match(r"\\\w", string)
        if (top or _UPWARDS.search(path)) and _escapes_from(path, folders, workspace):
            return str(string)
    return None


def _decided_elsewhere(parsed: ParsedCommand) -> str | None:
    """What a command would start, or do to a file, that this line does not say.

    ``rm -rf "$OUT"`` deletes whatever OUT is, and ``cat $(ls -A)`` prints whatever
    is there. In a program's other arguments that is everyday work. Where it says
    what to go to, delete, move, copy, write or print, it is the user's to allow.
    """

    for item in parsed.commands:
        if item.written:
            continue
        if starts_the_unknown(item):
            return "starting a program that a variable or a wildcard decides"
        program, words = program_of(item)
        if program in GOES:
            does, named = "going to a folder", list(_paths_in(words))
        elif program in _DELETES:
            does, named = "deleting files", list(_paths_in(words))
        elif program in _MOVES:
            does, named = "moving or copying files", list(_paths_in(words))
        elif program in _WRITERS:
            does, named = "writing files", list(_paths_in(words))
        elif program in PRINTS:
            does, named = "printing files", files_named(program, words)
            named += [target for sign, target in item.redirects if sign == "<"]
            if item.fed and changes_in_place(program, words):
                continue
        elif program in _RUNS_A_SCRIPT:
            # The first word is the script, and the rest are for it.
            does = "running a script"
            named = [word for word in words if not word.startswith("-")][:1]
        elif program == "find":
            does, named = "searching a folder", []
            for word in words:
                if word[:1] in "-!(":
                    break
                named.append(word)
        else:
            continue
        if item.fed:
            return f"{does} that another command names"
        if (item.expands or item.language == "cmd") and any(
            is_decided_elsewhere(word, item.language) for word in named
        ):
            return f"{does} that a variable or another command decides"
    return None


_NAME_IN_CODE = r"""(?:\b[bfru]{1,2})?['"`]([^'"`\s]{1,200})['"`]"""
_QUOTED = re.compile(_NAME_IN_CODE)
#: ``open('x', 'w')``, ``writeFileSync('x', ...)``, ``Path('x').write_text(...)`` and
#: ``copy('a', 'x')``.
_WRITTEN_IN_CODE = re.compile(
    rf"""\bopen\w*\(\s*(?:file\s*=\s*)?{_NAME_IN_CODE}\s*,"""
    rf"""\s*(?:[^()]{{0,80}}?\bmode\s*=\s*)?['"`]\w*[wax+]"""
    rf"""|(?:write|append)\w{{0,30}}\(\s*{_NAME_IN_CODE}|file_put_contents\(\s*{_NAME_IN_CODE}"""
    rf"""|\({_NAME_IN_CODE}\)\s*\.(?:write_|open\(\s*['"`]\w*[wax+])"""
    rf"""|\b(?:copy\w*|cp|cpsync|move|rename\w*|replace)\([^(),]{{1,200}},\s*{_NAME_IN_CODE}""",
    re.IGNORECASE,
)
#: The folder itself, by name, is what a walk through the project leaves out. It counts
#: where the folder is lost, gone to, or starts a path: ``Path('.git') / 'hooks'``.
_FOLDER_IN_CODE = re.compile(
    rf"\b(?:rmtree|rm|rmsync|rmdir\w*|removedirs|rename\w*|move|chdir)\("
    rf"\s*{_NAME_IN_CODE}"
    rf"|\({_NAME_IN_CODE}\)\s*\.(?:rename|replace|rmdir)\("
    r"|\b(?:join|resolve|path)\([^()\[]{0,80}?['\"`](\.(?:git|hg|svn))['\"`]\s*,"
    rf"|{_NAME_IN_CODE}\s*\)?\s*/\s*['\"\w]",
    re.IGNORECASE,
)


def _protected_in_code(code: str) -> str | None:
    """The same questions for what inline code names, as far as it can be told."""

    for name in _QUOTED.findall(code):
        if is_secret_path(name):
            return f"touching {name}, which may hold secrets"
        *folders, _ = name.replace("\\", "/").rstrip("/").split("/")
        if _VCS_PARTS.intersection(_parts("/".join(folders))):
            return "touching version control's own files"
    for names in _FOLDER_IN_CODE.findall(code):
        if any(_VCS_PARTS.intersection(_parts(name)) for name in names):
            return "touching version control's own files"
    for names in _WRITTEN_IN_CODE.findall(code):
        name = next(filter(None, names))
        reason = ask_before_write(posixpath.normpath(name.replace("\\", "/")))
        if reason:
            return f"writing {name}: {reason}"
    return None


def _placed(words: Sequence[str]) -> list[str]:
    """What ``cp a b`` writes: its last word, or something in that folder."""

    last = list(_paths_in(words))[1:][-1:]
    return [*last, *(f"{folder.rstrip('/')}/*" for folder in last)]


def _touches_protected(parsed: ParsedCommand) -> str | None:
    """What a command does that is asked about in every mode, or None."""

    for code in commands_as_code(parsed):
        found = _protected_in_code(code)
        if found:
            return found
    folder = ""
    for item in parsed.commands:
        if item.written:
            continue
        targets = [target for _, target in item.redirects]
        named = _paths_in(words_judged_as_paths(item))
        program, words = program_of(item)
        for word in (*named, *files_git_shows(item), *targets):
            names = spellings(word)
            if names is None:
                if program in PRINTS:
                    return f"printing {word}, more names than can be told"
                names = [word]
            if any(map(is_secret_path, names)):
                return f"touching {word}, which may hold secrets"
            if any(_VCS_PARTS.intersection(_parts(name)) for name in names):
                return "touching version control's own files"
            # In git, ``HEAD~1`` is the commit before.
            if is_short_name(word) and (program != "git" or "--no-index" in words):
                return f"touching {word}, a short name for a file that may hold secrets"
        written = [target for sign, target in item.redirects if sign in _WRITES]
        if any("$" in target.replace("$null", "") for target in written):
            return "writing to a path a variable decides"
        if program in _WRITERS:
            written += _paths_in(words)
        elif program in _MOVES:
            written += _placed(words)
        elif changes_in_place(program, words):
            written += files_named(program, words)
        for target in written:
            path = f"{folder}/{target}".replace("\\", "/")
            reason = ask_before_write(posixpath.normpath(path))
            if reason:
                return f"writing {target}: {reason}"
        if program in GOES and len(words) == 1:
            folder = f"{folder}/{words[0]}"
    return None


def evaluate_command(
    command: str,
    allowlist: Sequence[str] = (),
    *,
    workspace: Path | None = None,
) -> PolicyResult:
    """Block, ask about, or allow one command.

    The built-in denylist always wins. ``allowlist`` is the user's Full-auto
    list of command prefixes: when it is non-empty, anything not on it asks
    first instead of running unattended.
    """

    text = command.strip()
    if not text:
        return PolicyResult(Verdict.DENY, "empty command")
    parsed = read_command(text)
    lines = _spelled_out(parsed)
    for pattern, why in _DENY_PATTERNS:
        if _found(pattern, text, lines):
            return PolicyResult(Verdict.DENY, f"blocked: {why}")
    refused = _refused_redirect(parsed, workspace)
    if refused:
        return PolicyResult(Verdict.DENY, f"blocked: {refused}")
    if parsed.opaque:
        return PolicyResult(
            Verdict.NEEDS_APPROVAL,
            f"impossible to read to the end ({parsed.opaque})",
            always_ask=True,
        )
    protected = _touches_protected(parsed)
    if protected:
        return PolicyResult(Verdict.NEEDS_APPROVAL, protected, always_ask=True)
    changed = changes_the_system(parsed, _spelled_out(parsed, text_too=False))
    if changed:
        return PolicyResult(Verdict.NEEDS_APPROVAL, changed, always_ask=True)
    printed = printed_secret(parsed, workspace) if workspace is not None else None
    if printed:
        return PolicyResult(
            Verdict.NEEDS_APPROVAL,
            f"printing {printed}, which may hold secrets",
            always_ask=True,
        )
    outside = _names_outside(parsed, workspace)
    if outside:
        # Asked about in every mode, Full auto too (the owner's review,
        # 2026-11-08): the agent works in this folder, and anything beyond it
        # is the user's to allow.
        return PolicyResult(
            Verdict.NEEDS_APPROVAL,
            f"names {outside[:120]}, outside the workspace",
            always_ask=True,
        )
    unknown = _decided_elsewhere(parsed)
    if unknown:
        return PolicyResult(Verdict.NEEDS_APPROVAL, unknown, always_ask=True)
    for pattern, why in _DESTRUCTIVE_PATTERNS:
        if _found(pattern, text, lines):
            return PolicyResult(Verdict.NEEDS_APPROVAL, f"destructive: {why}")
    if _loses_files(parsed):
        return PolicyResult(
            Verdict.NEEDS_APPROVAL, "destructive: deletes or moves files"
        )
    if allowlist and not command_allowlisted(text, allowlist, workspace=workspace):
        return PolicyResult(
            Verdict.NEEDS_APPROVAL, "not on this workspace's command allowlist"
        )
    return PolicyResult(Verdict.ALLOW, "ordinary command")


def _loses_files(parsed: ParsedCommand) -> bool:
    return any(
        program_of(item)[0] in _LOSES for item in parsed.commands if not item.written
    )


def _program_words(item: SimpleCommand) -> list[str] | None:
    """A command's words as a prefix is compared with them, or None if it cannot be.

    Harmless variables in front are dropped, and any other refuses the command.
    ``python.exe`` and ``.venv/Scripts/python`` are ``python``. ``evil/pytest`` stays
    what it is.
    """

    words = list(item.words)
    while words:
        assignment = _ASSIGNMENT.match(words[0])
        if assignment is None:
            break
        if assignment.group(1) not in _SAFE_ENV:
            return None
        words.pop(0)
    if not words:
        return None
    lowered = [word.lower() for word in words]
    environment = _ENV_PROGRAM.match(words[0].replace("\\", "/"))
    if environment:
        lowered[0] = (environment.group(1) or environment.group(2)).lower()
    elif lowered[0].endswith((".exe", ".cmd")):
        lowered[0] = lowered[0].rsplit(".", 1)[0]
    if lowered[0] == "npx" and lowered[1:2] in (["--no-install"], ["--no"]):
        del lowered[1]
    return lowered


def command_allowlisted(
    command: str,
    allowlist: Sequence[str],
    *,
    workspace: Path | None = None,
) -> bool:
    """Whether every part of a command is on the list, and stays in the workspace.

    ``npm test && rm x`` is two commands, and so are ``npm test $(rm x)`` and
    ``npm test `rm x```: allowing ``npm test`` allows none of what comes with it. Nor
    does it allow ``pytest > ../../x``. What cannot be read, or depends on a variable
    that could point anywhere, is not on any list.
    """

    prefixes = [item.lower().split() for item in allowlist if item.strip()]
    parsed = read_command(command.strip())
    if not prefixes or not parsed.commands or parsed.opaque:
        return False
    if _touches_protected(parsed):
        return False
    for item, folders in where_each_runs(parsed, workspace):
        if item.other_reading:
            continue
        words = _program_words(item)
        if words is None or item.expands:
            return False
        if not any(
            words[: len(prefix)] == prefix
            and (prefix != _NOTHING_MORE or words == prefix)
            for prefix in prefixes
        ):
            return False
        if words[0] == "git" and any(w.startswith(_GIT_RISKY_FLAGS) for w in words):
            return False
        # Each of these names a program that ripgrep then runs.
        if words[0] == "rg" and any(
            word.split("=", 1)[0] in {"--pre", "--hostname-bin"} for word in words
        ):
            return False
        arguments = item.words[len(item.words) - len(words) + 1 :]
        for path in _paths_in(words_judged_as_paths(item)):
            if _escapes_from(path, folders, workspace):
                return False
        for _, target in item.redirects:
            if _escapes_from(target, folders, workspace):
                return False
        if words[0] == "cd":
            # Bare `cd` goes home, and `cd -` wherever it was before.
            if len(arguments) != 1 or arguments[0] == "-":
                return False
            target = arguments[0].replace("\\", "/")
            if target.startswith("/") or _DRIVE.match(target):
                return False
    return True


def command_only_reads(command: str, *, workspace: Path | None = None) -> bool:
    """Whether a command leaves the workspace as it found it, so needs no snapshot."""

    if not command_allowlisted(command, READ_ONLY_COMMANDS, workspace=workspace):
        return False
    parsed = read_command(command.strip())
    return not any(
        operator in _WRITES
        for item in parsed.commands
        for operator, _ in item.redirects
    )


#: Running one of these is only as safe as what it runs, so allowing it names exactly
#: that: ``python tools/gen.py``, never ``python``.
_INTERPRETERS = frozenset(
    {
        "bash",
        "bun",
        "cmd",
        "deno",
        "node",
        "perl",
        "php",
        "powershell",
        "pwsh",
        "python",
        "python3",
        "ruby",
        "sh",
        "zsh",
    }
)
#: The program alone says nothing about what these do: ``npm`` could be ``npm test``
#: or ``npm publish``. A prefix needs the subcommand.
_NEEDS_SUBCOMMAND = frozenset(
    {
        "cargo",
        "docker",
        "dotnet",
        "git",
        "go",
        "gradle",
        "make",
        "mvn",
        "npm",
        "npx",
        "pip",
        "pip3",
        "pnpm",
        "uv",
        "yarn",
    }
)
#: These run whatever comes after them, so a prefix of them would allow anything.
_RUNS_ANOTHER = frozenset(
    {
        "busybox",
        "command",
        "doas",
        "env",
        "eval",
        "exec",
        "invoke-expression",
        "iex",
        "nice",
        "nohup",
        "parallel",
        "runas",
        "source",
        "start",
        "start-process",
        "sudo",
        "time",
        "timeout",
        "watch",
        "xargs",
    }
)
#: ``npm run`` is any script at all, so the script's name belongs to the prefix.
_SCRIPT_RUNNERS = frozenset({"npm", "pnpm", "yarn", "bun"})
_SUBCOMMAND = re.compile(r"^[a-z][a-z0-9:_-]*$")
_MAX_PREFIX_WORDS = 3


def suggest_allow_prefix(command: str, *, workspace: Path | None = None) -> str | None:
    """The narrowest useful prefix to offer as "Always allow", or None to offer none.

    Only a single, plain command qualifies. A chain would stand for what its first
    part does, and anything destructive, protected or reaching the network is meant
    to be asked about each time.
    """

    text = command.strip()
    if evaluate_command(text, workspace=workspace).verdict is not Verdict.ALLOW:
        return None
    if command_requests_network(text):
        return None
    parsed = parse_command(text)
    if parsed.opaque or len(parsed.commands) != 1:
        return None
    item = parsed.commands[0]
    if item.expands or item.redirects:
        return None
    words = _program_words(item)
    if words is None or "/" in words[0].replace("\\", "/"):
        return None
    program, rest = words[0], words[1:]
    if program in _RUNS_ANOTHER:
        return None
    if program in _INTERPRETERS:
        if rest[:1] == ["-m"] and len(rest) > 1 and _SUBCOMMAND.match(rest[1]):
            return " ".join((program, "-m", rest[1]))
        if rest and not rest[0].startswith("-") and not _escapes(rest[0]):
            return " ".join((program, rest[0]))
        return None
    prefix = [program]
    for word in rest:
        if len(prefix) == _MAX_PREFIX_WORDS or not _SUBCOMMAND.match(word):
            break
        prefix.append(word)
    if program in _NEEDS_SUBCOMMAND and len(prefix) < 2:
        return None
    if program in _SCRIPT_RUNNERS and prefix[1:] == ["run"]:
        return None
    return " ".join(prefix)


def review_detail(result: PolicyResult) -> str:
    """What the approval dialog says about a command, in plain words.

    The dialog used to show the policy's internal label -- "ordinary command"
    -- as its only explanation of what was being asked.
    """

    if result.verdict is Verdict.NEEDS_APPROVAL:
        return (
            f"The command policy flags this as {result.reason}. "
            "Check what it will change before allowing it."
        )
    return (
        "Runs in the workspace folder. The "
        "command policy did not flag it as "
        "destructive."
    )


def command_requests_network(command: str) -> bool:
    """Return whether a command's ordinary purpose involves network egress.

    This closes the obvious ``network=false`` bypass. Arbitrary trusted host
    programs can still open sockets, which is why local execution is not treated
    as an isolation boundary.
    """
    text = command.strip()
    parsed = read_command(text)
    lines = _spelled_out(parsed)
    return any(
        _found(pattern, text, lines) for pattern in _NETWORK_PATTERNS
    ) or reaches_the_network(parsed)


def command_capabilities(command: str) -> tuple[str, ...]:
    """Return extra granular capabilities required by a shell command."""
    text = command.strip()
    parsed = read_command(text)
    lines = _spelled_out(parsed)
    capabilities: list[str] = []
    if _found(_PACKAGE_INSTALL_PATTERN, text, lines):
        capabilities.append("package_installation")
    if _found(_GIT_REMOTE_PATTERN, text, lines):
        capabilities.append("git_remote")
    elif _found(_GIT_WRITE_PATTERN, text, lines):
        capabilities.append("git_write")
    elif re.search(r"\bgit\b", text, _I):
        capabilities.append("git_read")
    if _found(_FILESYSTEM_DELETE_PATTERN, text, lines) or _loses_files(parsed):
        capabilities.append("filesystem_delete")
    return tuple(capabilities)
