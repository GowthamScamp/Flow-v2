"""What git would show of a file that may hold secrets, without naming it.

``cat .env`` names the file, and the policy asks. ``git show HEAD`` and ``git log -p``
print it just the same when a commit has it, long after it was deleted. Whether one
does only git can tell, so this asks git for the names a command would show, never for
what is in them. Most repositories hold no such file, and there nobody is asked.

What git cannot answer in time counts as a yes.
"""

from __future__ import annotations

import asyncio
import re
import shutil
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from ...sandbox.protected import (
    _SECRET_DIRS,
    _SECRET_NAMES,
    _SECRET_SUFFIXES,
    is_secret_path,
)
from .git_run import run_git
from .shell_folders import program_of, where_each_runs
from .shell_parse import SimpleCommand
from .shell_reading import read_command

#: How long git may take to say which files a command would show.
LIMIT_S = 2.0
_MAX_KEPT = 200
SLOW = "Git history that Git took too long to look through"
#: Git was there and could not be started.
UNSEEN = "Git history that Flow could not look through"
#: The files ``is_secret_path`` knows, for git to look for. It has the last word.
_PATHS = tuple(
    f":(top,icase,glob)**/{glob}"
    for glob in (
        *sorted(_SECRET_NAMES),
        ".env.*",
        *(f"*{suffix}" for suffix in _SECRET_SUFFIXES),
        *(f"{folder}/**" for folder in sorted(_SECRET_DIRS)),
    )
)
#: Git says the first of a name that is no commit's but a stored file's, and one of the
#: others of a name nothing has, for which it shows nothing either.
_A_FILE = "dereferences to"
_NO_SUCH = re.compile(
    r"bad revision|unknown revision|bad object|does not have any commits|ambiguous"
    r" argument",
    re.IGNORECASE,
)
#: Options before git's subcommand that change nothing about what it shows, and those
#: that take the next word.
_PLAIN_GLOBAL = frozenset(
    {"--no-optional-locks", "--no-pager", "--paginate", "-P", "-p"}
)
#: These show what is in the files a commit changed.
_SHOWS = frozenset({"diff", "log", "reflog", "show", "whatchanged"})
#: So do these, in ways not worth telling apart: any secret file ever kept counts.
_SHOWS_ANY = frozenset(
    {
        "archive",
        "bundle",
        "cat-file",
        "diff-files",
        "diff-index",
        "diff-tree",
        "difftool",
        "fast-export",
        "format-patch",
        "range-diff",
    }
)
_PATCH = (
    "--binary",
    "--cc",
    "--color-words",
    "--dd",
    "--diff-merges",
    "--full-diff",
    "--function-context",
    "--patch",
    "--patch-with-raw",
    "--patch-with-stat",
    "--remerge-diff",
    "--unified",
    "--word-diff",
)
#: ``-p``, ``-u``, ``-U5``, ``-c``, ``-W`` and ``-L1,9:x``, alone or with others.
_SHORT_PATCH = re.compile(r"^-(?:[a-zA-Z]*[pucW]|[a-zA-Z]*U\d*|L.*)$")
_NO_PATCH = frozenset(
    {
        "--compact-summary",
        "--dirstat",
        "--name-only",
        "--name-status",
        "--no-patch",
        "--numstat",
        "--quiet",
        "--shortstat",
        "--stat",
        "--summary",
        "-q",
        "-s",
    }
)
#: Options that leave which commits and files are shown as they are, or make them fewer.
_NARROWS = re.compile(
    r"^(?:-\d+|-n\d*|-[bwz]|-[SG].*|--(?:abbrev|abbrev-commit|after|author|before"
    r"|cached|color|committer|date|decorate|format|graph|grep|ignore-\S+|max-count"
    r"|merges|no-color|no-decorate|no-ext-diff|no-merges|no-renames|no-textconv"
    r"|oneline|pretty|relative|reverse|since|skip|staged|topo-order|until)(?:=.*)?)$"
)
_REVISION = re.compile(r"^[^-\s:][\w./~^@{}+-]{0,200}$")


#: Options whose value may be the next word: ``-n 3``. Taken for a revision, it would
#: be one git does not know.
_TAKES_THE_NEXT = frozenset(
    {
        "--after",
        "--author",
        "--before",
        "--committer",
        "--date",
        "--grep",
        "--max-count",
        "--since",
        "--skip",
        "--until",
        "-G",
        "-L",
        "-S",
        "-e",
        "-n",
    }
)
#: More commits than this, and they are looked for like any others.
_MAX_COMMITS = 200
#: The files each commit changed, and nothing else of it.
_FILES_OF = ("log", "-m", "--format=", "--name-only")


def _patch(words: Sequence[str]) -> bool:
    for word in words:
        name = word.split("=", 1)[0]
        if _SHORT_PATCH.match(word):
            return True
        # Git takes the start of a long option for all of it.
        if len(name) > 4 and any(option.startswith(name) for option in _PATCH):
            return True
    return False


def _quiet(words: Sequence[str]) -> bool:
    return any(word.split("=", 1)[0] in _NO_PATCH for word in words)


class _Asked:
    """One git command that would show what is in files."""

    def __init__(self, action: str, words: Sequence[str], folder: str | None) -> None:
        self.action = action
        self.words = list(words)
        #: Where git was told to go first (``-C``), or None if it is not this folder.
        self.folder = folder


def _asked(item: SimpleCommand) -> _Asked | None:
    """The git command in this one, if what it shows has to be asked about."""

    program, words = program_of(item)
    if program != "git":
        return None
    folder: str | None = ""
    at = 0
    while at < len(words) and words[at].startswith("-"):
        if words[at] == "-C" and at + 1 < len(words) and folder is not None:
            folder = (
                f"{folder}/{words[at + 1]}".lstrip("/") if folder else words[at + 1]
            )
            at += 2
        elif words[at] == "-c":
            at += 2
        else:
            if words[at] not in _PLAIN_GLOBAL:
                folder = None  # another repository, or one git cannot be asked about
                at += words[at] in {"--git-dir", "--work-tree", "--namespace"}
            at += 1
    if at >= len(words):
        return None
    action, rest = words[at], words[at + 1 :]
    before = rest[: rest.index("--")] if "--" in rest else rest
    shows = False
    if action in {"show", "diff"}:
        shows = _patch(before) or not _quiet(before)
    elif action in {"log", "reflog", "whatchanged"}:
        shows = _patch(before) or (action == "whatchanged" and not _quiet(before))
    elif action == "stash":
        shows = before[:1] in (["show"], ["list"]) and _patch(before)
        action = "any"
    elif action == "cat-file":
        shows = not {"-e", "-s", "-t"} & set(before)
        action = "any"
    elif action == "grep":
        # With a commit to look in; the files here are judged by secret_reads.py.
        plain = [word for word in before if not word.startswith("-")]
        shows = len(plain) > 1 and all(map(_REVISION.match, plain[1:]))
        action = "grep"
    elif action in _SHOWS_ANY:
        shows, action = True, "any"
    if not shows:
        return None
    return _Asked(action, rest, folder)


def _is_file(root: Path, word: str) -> bool:
    try:
        return (root / word).exists()
    except (OSError, ValueError):
        return False


#: The answer to one question about one state of a repository's branches.
_answers: dict[tuple[str, str, _Question], str] = {}


class _NoSuchRevision(Exception):
    """Git knows no revision of a name taken for one."""


async def _lines(git: str, root: Path, argv: list[str]) -> list[str] | None:
    """What git answers, or None if it cannot say in time."""

    done = await run_git(git, root, argv, LIMIT_S)
    if done.timed_out:
        return None
    if done.returncode:
        if _NO_SUCH.search(done.stderr) and _A_FILE not in done.stderr:
            raise _NoSuchRevision
        return None
    return [line for line in re.split(r"[\0\n]", done.stdout) if line.strip()]


@dataclass(frozen=True)
class _Question:
    """What to ask git about one command."""

    #: Each names files the command would show.
    names: tuple[tuple[str, ...], ...]
    #: Whether the answer holds until a branch moves.
    lasts: bool = True
    #: Asked first, where the command shows only so many commits: which they are.
    commits: tuple[str, ...] = ()


_EVER = _Question(
    (
        (
            "log",
            "--all",
            "--reflog",
            "--full-history",
            "-m",
            "--format=",
            "--name-only",
        ),
        ("ls-files", "--cached"),
    )
)


def _counted(options: Sequence[Sequence[str]]) -> int | None:
    """How many commits ``-3``, ``-n 3`` and ``--max-count=3`` leave."""

    for option in options:
        found = re.fullmatch(r"-(?:n|-max-count=?)?(\d+)", "".join(option))
        if found:
            return int(found[1])
    return None


def _question(asked: _Asked, root: Path) -> _Question | None:
    """What to ask git. None: nothing the command shows can be a secret file."""

    options: list[list[str]] = []
    plain: list[str] = []
    paths: list[str] = []
    at = 0
    while at < len(asked.words):
        word = asked.words[at]
        at += 1
        if word == "--":
            paths = asked.words[at:]
            break
        if not word.startswith("-"):
            plain.append(word)
        elif word in _TAKES_THE_NEXT and at < len(asked.words):
            options.append([word, asked.words[at]])
            at += 1
        else:
            options.append([word])
    names = {option[0] for option in options}
    if asked.action == "grep" and "-e" not in names:
        plain = plain[1:]  # what it looks for
    # ``HEAD:src/app.py`` names its file, which the policy has judged.
    files = [word for word in plain if ":" in word]
    if files and len(files) == len(plain):
        return None
    plain = [word for word in plain if word not in files]
    revisions = [word for word in plain if not _is_file(root, word)]
    if asked.action == "grep" and not revisions:
        return None
    paths += [word for word in plain if word not in revisions]
    named = paths and all(
        _is_file(root, path) and (root / path).is_file() for path in paths
    )
    if named and "--follow" not in names:
        return None  # The files are named, so the policy has judged them.
    narrows = [option for option in options if _NARROWS.match(option[0])]
    others = [option[0] for option in options if option not in narrows]
    if (
        asked.action not in {"diff", "log", "show"}
        or not all(
            _SHORT_PATCH.match(name)
            or _patch([name])
            or name.split("=", 1)[0] in _NO_PATCH
            for name in others
        )
        or not all(map(_REVISION.match, revisions))
    ):
        return _EVER
    if asked.action == "diff":
        cached = ["--cached"] if {"--cached", "--staged"} & names else []
        # What is changed here can change at any time.
        argv = ("diff", "--name-only", "--no-ext-diff", *cached, *revisions)
        return _Question((argv,), lasts=False)
    if asked.action == "show":
        # A stored file has a name of the same kind, and git would print it.
        shown = [
            word if ".." in word or word[0] == "^" else f"{word}^{{commit}}"
            for word in revisions
        ]
        return _Question(((*_FILES_OF, "--no-walk", *(shown or ["HEAD"])),))
    count = _counted(options)
    if count is not None and count <= _MAX_COMMITS:
        # Looking through all of a long history for three commits takes too long.
        which = [word for option in narrows for word in option]
        argv = ("log", "--format=%H", *which, *revisions, "--", *paths)
        return _Question((), commits=argv)
    return _Question(((*_FILES_OF, "--full-history", *(revisions or ["HEAD"])),))


async def _state(git: str, root: Path) -> str | None:
    """Where every branch is, so that an answer is kept until one moves."""

    done = await run_git(git, root, ["for-each-ref", "--format=%(objectname)"], LIMIT_S)
    head = await run_git(git, root, ["rev-parse", "HEAD"], LIMIT_S)
    if done.timed_out or head.timed_out or done.returncode:
        return None
    return f"{head.stdout}{hash(done.stdout)}"


async def _first_secret(git: str, root: Path, question: _Question) -> str | None:
    names = question.names
    if question.commits:
        commits = await _lines(git, root, list(question.commits))
        if commits is None:
            return SLOW
        if not commits:
            return None
        names = ((*_FILES_OF, "--no-walk", *commits),)
    for argv in names:
        found = await _lines(git, root, [*argv, "-z", "--", *_PATHS])
        if found is None:
            return SLOW
        for name in found:
            if is_secret_path(name.strip()):
                return name.strip()
    return None


async def _shown_in(git: str, root: Path, asked: _Asked) -> str | None:
    question = _question(asked, root)
    if question is None:
        return None
    try:
        return await _answer(git, root, question)
    except _NoSuchRevision:
        # The command's words were not what they were taken for. Then any secret
        # file ever kept counts.
        return await _answer(git, root, _EVER)


async def _answer(git: str, root: Path, question: _Question) -> str | None:
    if not question.lasts:
        return await _first_secret(git, root, question)
    state = await _state(git, root)
    key = (str(root), state or "", question)
    if state is not None and key in _answers:
        return _answers[key] or None
    answer = await _first_secret(git, root, question)
    if state is not None:
        if len(_answers) >= _MAX_KEPT:
            _answers.clear()
        _answers[key] = answer or ""
    return answer


def _repository(folder: Path) -> bool:
    return any((place / ".git").exists() for place in (folder, *folder.parents))


async def secret_git_shows(command: str, workspace: Path) -> str | None:
    """The first file that may hold secrets which a command would have git show."""

    if "git" not in command.lower().replace("\\", ""):
        return None
    git = shutil.which("git")
    if git is None:
        return None
    try:
        return await _shown_by(git, command, workspace)
    except OSError:
        return UNSEEN


async def _shown_by(git: str, command: str, workspace: Path) -> str | None:
    parsed = await asyncio.to_thread(read_command, command.strip())
    for item, folders in where_each_runs(parsed, workspace):
        asked = None if item.written else _asked(item)
        if asked is None:
            continue
        if asked.folder is None:
            return "another repository's files"
        for folder in folders:
            root = workspace / folder / asked.folder
            if not await asyncio.to_thread(root.is_dir):
                continue
            if not await asyncio.to_thread(_repository, root):
                continue
            shown = await _shown_in(git, root, asked)
            if shown is not None:
                return shown
    return None


async def secret_in_revision(
    git: str, workspace: Path, action: str, revision: str = "", *, staged: bool = False
) -> str | None:
    """The same for the git tool, which has no command line: ``show`` and ``diff``.

    Raises ``OSError`` when git cannot be started."""

    words = ["--cached"] if staged else [revision] if revision else []
    return await _shown_in(git, workspace, _Asked(action, words, ""))


__all__ = ["SLOW", "secret_git_shows", "secret_in_revision"]
