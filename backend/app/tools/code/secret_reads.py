"""Which secret file a command would print without naming it.

``cat .env`` names the file, and the policy asks. ``cat .env*`` and
``grep -rn API_KEY .`` print it just the same. A search prints only the lines it
finds, so it counts only where it could find something: otherwise every
``grep -rn TODO .`` in a project that has an ``.env`` would ask.

This reads what is in the workspace, never what a command would do with it. What it
cannot tell, it takes as a yes.
"""

from __future__ import annotations

import os
import re
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from ...sandbox.protected import is_secret_path
from ...sandbox.shell import host_shell
from .shell_folders import place_in_workspace, program_of, where_each_runs
from .shell_parse import ParsedCommand, SimpleCommand
from .workspace_files import SKIP_DIRS, _ignore_spec, expand_braces

#: Folders and files looked at, nearest first, so a giant tree cannot stall a command.
_MAX_ENTRIES = 20_000
_MAX_SECRET_BYTES = 1_000_000
_WILD = re.compile(r"[*?\[{]")

#: Programs that print the files they are given, or copy them to another name.
_PRINTS = frozenset(
    {
        "awk",
        "base64",
        "bat",
        "cat",
        "copy",
        "copy-item",
        "cp",
        "cut",
        "diff",
        "gc",
        "get-content",
        "head",
        "jq",
        "less",
        "more",
        "nl",
        "od",
        "paste",
        "sed",
        "sort",
        "strings",
        "tac",
        "tail",
        "tar",
        "type",
        "xxd",
        "yq",
        "zip",
    }
)
_GREPS = frozenset({"grep", "egrep", "fgrep"})
#: What git shows of a file named after a colon, or at the end of a range of lines.
_GIT_SHOWS = frozenset(
    {"annotate", "archive", "blame", "cat-file", "diff", "log", "show"}
)


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


#: Options whose value is the next word, so that it is not taken for a path.
_GREP_VALUES = _words(
    "-e -f -m -A -B -C -d -D --regexp --file --max-count --after-context "
    "--before-context --context --directories --devices --include --exclude "
    "--exclude-dir --exclude-from --label --binary-files"
)
_RG_VALUES = _words(
    "-e -f -g -t -T -m -A -B -C -d -j -M -r -E --regexp --file --glob --iglob "
    "--type --type-not --max-count --after-context --before-context --context "
    "--max-depth --threads --max-columns --replace --encoding --engine --sort "
    "--sortr --ignore-file --max-filesize --color --colors --context-separator "
    "--path-separator --field-match-separator --field-context-separator "
    "--dfa-size-limit --regex-size-limit --type-add --type-clear --pre --pre-glob"
)
#: These print names or numbers, and no line of any file.
_NAMES_ONLY = _words(
    "-l -c -q --files-with-matches --files-without-match --count --count-matches "
    "--quiet --silent --files --type-list"
)
#: ripgrep's names for the kinds of file that can be secret ones.
_RG_TYPES = {
    "all": ("*",),
    "json": ("*.json",),
    "sh": (".env", "*.env"),
    "tf": ("*.tfvars", "*.tfvars.json"),
    "toml": ("*.toml",),
    "yaml": ("*.yaml", "*.yml"),
}


@dataclass
class _Read:
    """Which files a command reads, and what of them it prints."""

    #: Files, folders and wildcards, as the command names them.
    places: list[str]
    #: Folders with everything in them, not only the files named.
    deep: bool = False
    #: What a file's name must fit, and must not. Empty: any file.
    only: Sequence[str] = ()
    never: Sequence[str] = ()
    #: What a line must hold to be printed. None: all of it is.
    patterns: Sequence[str] | None = None
    #: Whether it passes by hidden files, and those .gitignore names.
    skips_hidden: bool = False
    skips_ignored: bool = False
    #: Whether a letter in a pattern also stands for the other case.
    any_case: bool = True


def _options(
    words: Sequence[str], with_value: frozenset[str]
) -> tuple[list[tuple[str, str]], list[str]]:
    """A command's options with their values, and its other words."""

    options: list[tuple[str, str]] = []
    rest: list[str] = []
    left = deque(words)
    while left:
        word = left.popleft()
        if word == "--":
            rest.extend(left)
            break
        if word.startswith("--"):
            name, given, value = word.partition("=")
            # GNU programs take the start of a long option for all of it.
            whole = [option for option in with_value if option.startswith(name)]
            name = whole[0] if len(whole) == 1 else name
            if not given and name in with_value and left:
                value = left.popleft()
            options.append((name, value))
        elif word.startswith("-") and len(word) > 1:
            for at, letter in enumerate(word[1:], start=2):
                if f"-{letter}" in with_value:
                    value = word[at:] or (left.popleft() if left else "")
                    options.append((f"-{letter}", value))
                    break
                options.append((f"-{letter}", ""))
        else:
            rest.append(word)
    return options, rest


def _values(options: Iterable[tuple[str, str]], *names: str) -> list[str]:
    return [value for name, value in options if name in names]


def _searched(
    options: list[tuple[str, str]], rest: list[str]
) -> tuple[Sequence[str] | None, list[str]]:
    """What a search looks for (None: it cannot be told), and where."""

    given = _values(options, "-e", "--regexp")
    names = {name for name, _ in options}
    from_file = bool(names & {"-f", "--file"})
    if not given and not from_file and rest:
        given, rest = rest[:1], rest[1:]
    if (
        from_file
        or "-v" in names
        # GNU programs take the start of a long option for all of it.
        or any(name.startswith(("--inv", "--passthr")) for name in names)
    ):
        return None, rest
    return given, rest


def _any_case(names: Iterable[str], patterns: Sequence[str] | None) -> bool:
    return any(
        name in {"-i", "-y", "-S", "--smart-case"} or name.startswith("--ig")
        for name in names
    ) or any(pattern.startswith("(?") for pattern in patterns or ())


def _grep(words: Sequence[str]) -> _Read | None:
    options, rest = _options(words, _GREP_VALUES)
    names = {name for name, _ in options}
    if names & _NAMES_ONLY or "-L" in names:
        return None
    patterns, places = _searched(options, rest)
    deep = (
        bool(names & {"-r", "-R"})
        or any(name.startswith(("--rec", "--deref")) for name in names)
        or "recurse" in _values(options, "-d", "--directories")
    )
    return _Read(
        places or (["."] if deep else []),
        deep,
        _values(options, "--include"),
        _values(options, "--exclude", "--exclude-dir"),
        patterns,
        any_case=_any_case(names, patterns),
    )


def _ripgrep(words: Sequence[str], piped: bool) -> _Read | None:
    options, rest = _options(words, _RG_VALUES)
    names = [name for name, _ in options]
    if _NAMES_ONLY.intersection(names):
        return None
    patterns, places = _searched(options, rest)
    free = names.count("-u") + names.count("--unrestricted")
    globs = _values(options, "-g", "--glob", "--iglob")
    only = [glob for glob in globs if not glob.startswith("!")]
    kinds = _values(options, "-t", "--type")
    if kinds and not only and "--type-add" not in names:
        only = [glob for kind in kinds for glob in _RG_TYPES.get(kind, ())]
        if not only:
            return None
    # A file a glob asks for is read, hidden and ignored or not.
    return _Read(
        # With nowhere named it reads what is piped in, and else the folder.
        places or ([] if piped else ["."]),
        True,
        only,
        [glob[1:] for glob in globs if glob.startswith("!")],
        patterns,
        skips_hidden=not only and free < 2 and not {"--hidden", "-."} & set(names),
        skips_ignored=not only
        and not free
        and not any(name.startswith("--no-ignore") for name in names),
        # A file of the user's own settings may ask for it.
        any_case="RIPGREP_CONFIG_PATH" in os.environ or _any_case(names, patterns),
    )


def _findstr(words: Sequence[str]) -> _Read | None:
    switches = [word.lower() for word in words if word.startswith(("/", "-"))]
    rest = [word for word in words if not word.startswith(("/", "-"))]
    # One letter each, together or apart: /s /i /n is also /sin.
    letters = {letter for word in switches if ":" not in word for letter in word}
    if "m" in letters:
        return None
    literal = [word[3:] for word in words if word[:3].lower() == "/c:"]
    patterns: Sequence[str] | None = literal
    if not literal and rest:
        patterns, rest = rest[0].split(), rest[1:]
    if letters & {"v", "x"} or any(word.startswith("/g:") for word in switches):
        patterns = None
    if "s" in letters:
        names = [PurePosixPath(word.replace("\\", "/")).name for word in rest]
        return _Read(["."], True, names, patterns=patterns)
    return _Read(rest, patterns=patterns)


def _read(item: SimpleCommand, program: str, words: Sequence[str]) -> _Read | None:
    """What one command reads that it does not name outright."""

    if program in _GREPS:
        return _grep(words)
    if program == "rg":
        return _ripgrep(words, item.piped)
    if program == "findstr":
        return _findstr(words)
    if program in {"select-string", "sls"}:
        # Its switches take whole words; any of them may be the place it looks in.
        return _Read([word for word in words if not word.startswith("-")])
    if program == "git" and words[:1] == ["grep"]:
        searched = _grep(["-r", *(word for word in words[1:] if word != "--no-index")])
        if searched is not None and "--no-index" not in words:
            # Only files git keeps, which one it was told to ignore seldom is.
            searched.skips_ignored = True
        return searched
    places = [word for word in words if not word.startswith("-")]
    if program == "git":
        if words[:1] == ["diff"] and "--no-index" in words:
            return _Read(places[1:], True)
        if words[:1] in (["blame"], ["annotate"]):
            return _Read(places[1:])
        return None
    if program not in _PRINTS:
        return None
    # What is read in with "<" is printed as a file named is.
    places += [target for operator, target in item.redirects if operator == "<"]
    options, _ = _options(words, frozenset())
    deep = any(name == "-r" or name.startswith("--rec") for name, _ in options)
    return _Read(places, program == "diff" and deep)


def _secret_files(workspace: Path) -> list[str]:
    """The files in a workspace that may hold secrets, those nearest the top first."""

    found: list[str] = []
    folders = deque([("", workspace)])
    seen = 0
    while folders and seen < _MAX_ENTRIES:
        inside, folder = folders.popleft()
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError:
            continue
        for entry in entries:
            seen += 1
            relative = f"{inside}{entry.name}"
            if entry.is_dir(follow_symlinks=False) and not entry.is_junction():
                if entry.name not in SKIP_DIRS:
                    folders.append((f"{relative}/", Path(entry.path)))
            elif is_secret_path(relative):
                found.append(relative)
    return found


def _matches(parts: Sequence[str], wanted: Sequence[str]) -> bool:
    """A path against a wildcard, folder by folder, whatever the case."""

    if not wanted:
        return not parts
    if wanted[0] == "**":
        return any(_matches(parts[at:], wanted[1:]) for at in range(len(parts) + 1))
    return (
        bool(parts)
        and fnmatchcase(parts[0].lower(), wanted[0].lower().replace("[^", "[!"))
        and _matches(parts[1:], wanted[1:])
    )


def _fits(path: str, glob: str) -> bool:
    """Whether a wildcard stands for this path, as the shell would spell it out."""

    parts, wild = path.split("/"), glob.split("/")
    if not _matches(parts, wild):
        return False
    if host_shell().kind == "powershell" or "**" in wild:
        return True
    # A star does not stand for the dot a hidden file's name starts with.
    return all(
        wanted[:1] == "." or part[:1] != "."
        for part, wanted in zip(parts, wild, strict=False)
    )


def _is_ignored(path: str, workspace: Path) -> bool:
    """Whether ripgrep passes this file by, for a .gitignore in a repository."""

    if not any(
        (folder / ".git").exists() for folder in (workspace, *workspace.parents)
    ):
        return False
    file = PurePosixPath(path)
    # The nearest rule about it decides, and may take back one further up.
    for folder in file.parents:
        spec = _ignore_spec(workspace / folder)
        ruled = spec and spec.check_file(str(file.relative_to(folder))).include
        if ruled is not None:
            return bool(ruled)
    return False


#: Where the plain letters of a pattern may not be what it looks for: (?...) in all
#: its forms, a group there may be none of, letters written as codes (\\x41), and
#: sets inside sets.
_UNTOLD = re.compile(
    r"\(\?|\\?\)\\?[*?{]|\\(?![bBwWsSdDntr])[0-9A-Za-z]|\[[^\]]*\[(?!:)"
)


def _must_hold(pattern: str) -> list[list[str]] | None:
    """For each way a search pattern can match, texts the line then has to hold.

    None when that cannot be told. Every search program has its own rules, so only
    what they agree on counts: a letter that is plainly there in all of them.
    """

    text = pattern.removeprefix("(?i)")
    if _UNTOLD.search(text):
        return None
    # A set of characters stands for one, and a count for none or many of the one
    # before it, whatever they hold.
    text = re.sub(r"\[\^?\]?(?:\[:\^?\w+:\]|[^\]])*\]", ".", text)
    text = re.sub(r"(?:\\.|[^\\])?\\?\{[^}]*\}", ".", text)
    text = re.sub(r"(?:\\.|[^\\])?(?:[*?]|\\[*?])", ".", text)
    ways: list[list[str]] = []
    for way in re.split(r"\\?\||\n", text):
        ways.append([piece for piece in re.split(r"\\.|[.^$+()\\]", way) if piece])
    return ways


def _may_find(patterns: Sequence[str] | None, file: Path, any_case: bool) -> bool:
    if patterns is None:
        return True
    try:
        if file.stat().st_size > _MAX_SECRET_BYTES:
            return True
        data = file.read_bytes()
    except OSError:
        return True
    if b"\0" in data:
        return True
    text = data.decode("utf-8", errors="replace")
    if any_case:
        text = text.lower()
    for pattern in patterns:
        ways = _must_hold(pattern)
        if ways is None or any(
            all((piece.lower() if any_case else piece) in text for piece in way)
            for way in ways
        ):
            return True
    return False


def _place_taking_in(
    read: _Read, secret: str, folder: str, workspace: Path
) -> str | None:
    """Which place a command reads takes in this file. "" is the workspace itself."""

    above = [str(parent) for parent in PurePosixPath(secret).parents][:-1]
    covers = [secret, *(above if read.deep else ())]
    for word in read.places:
        for spelled in expand_braces(word):
            place = place_in_workspace(spelled, folder, workspace)
            if place is None:
                continue
            if not place:
                if read.deep:
                    return place
            elif any(
                os.path.normcase(place) == os.path.normcase(path)
                or (_WILD.search(place) and _fits(path, place))
                for path in covers
            ):
                return place
    return None


def _reaches(read: _Read, secret: str, folder: str, workspace: Path) -> bool:
    """Whether what a command reads takes in this file."""

    place = _place_taking_in(read, secret, folder, workspace)
    if place is None:
        return False
    parts = PurePosixPath(secret).parts

    def named(globs: Sequence[str]) -> bool:
        return any(
            _matches(path, glob.strip("/").split("/"))
            for given in globs
            for glob in expand_braces(given)
            for path in (parts, *([part] for part in parts))
        )

    if (read.only and not named(read.only)) or named(read.never):
        return False
    below = parts[len(PurePosixPath(place).parts) :]
    if not below:
        return True  # The file itself was asked for.
    if read.skips_hidden and any(part.startswith(".") for part in below):
        return False
    return not (read.skips_ignored and _is_ignored(secret, workspace))


def _over_files(parsed: ParsedCommand) -> dict[str, list[str]]:
    """What each ``for`` loop goes through, by its variable, as a command names it."""

    loops: dict[str, list[str]] = {}
    for item in parsed.commands:
        words = [word for word in item.words if word != "do"]
        if words[:1] == ["for"] and words[2:3] == ["in"]:
            for name in (f"${words[1]}", f"${{{words[1]}}}"):
                loops.setdefault(name, []).extend(words[3:])
    return loops


def files_git_shows(item: SimpleCommand) -> list[str]:
    """What ``git show HEAD:secrets.json`` and ``git log -L 1,3:secrets.json`` name
    after a colon."""

    program, words = program_of(item)
    if program != "git" or not _GIT_SHOWS.intersection(words[:1]):
        return []
    return [word.rpartition(":")[2] for word in words if ":" in word]


def words_judged_as_paths(item: SimpleCommand) -> list[str]:
    """A command's arguments without what a search looks for: ``process.env`` in
    ``grep -rn process.env src`` is no file."""

    program, words = program_of(item)
    skipped = 0
    if program == "git" and words[:1] == ["grep"]:
        skipped = 1
    elif program not in _GREPS and program != "rg":
        return item.words[1:]
    known = _RG_VALUES if program == "rg" else _GREP_VALUES
    options, rest = _options(words[skipped:], known)
    given = {"-e", "--regexp", "-f", "--file"} & {name for name, _ in options}
    judged = list(item.words[1:])
    if rest and not given:
        # The first word like it. Is it there twice, the other one still counts.
        judged.remove(rest[0])
    return judged


def printed_secret(parsed: ParsedCommand, workspace: Path) -> str | None:
    """The first file that may hold secrets which a command would print, or None."""

    secrets: list[str] | None = None
    loops = _over_files(parsed)
    for item, folders in where_each_runs(parsed, workspace):
        program, words = program_of(item)
        if not program:
            continue
        words = [spelled for word in words for spelled in loops.get(word, [word])]
        read = _read(item, program, words)
        if read is None or not (read.deep or any(map(_WILD.search, read.places))):
            continue
        if secrets is None:
            secrets = _secret_files(workspace)
        for secret in secrets:
            if any(
                _reaches(read, secret, folder, workspace) for folder in folders
            ) and _may_find(read.patterns, workspace / secret, read.any_case):
                return secret
    return None


__all__ = ["files_git_shows", "printed_secret", "words_judged_as_paths"]
