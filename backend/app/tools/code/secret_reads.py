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
import time
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from ...sandbox.protected import is_secret_path
from ...sandbox.shell import host_shell
from .shell_folders import place_in_workspace, program_of, where_each_runs
from .shell_parse import ParsedCommand, SimpleCommand
from .shell_reading import is_decided_elsewhere, spell_ranges
from .workspace_files import SKIP_DIRS, _ignore_spec, expand_braces

#: Folders and files looked at, nearest first, so a giant tree cannot stall a command.
_MAX_ENTRIES = 20_000
_MAX_SECRET_BYTES = 1_000_000
_WILD = re.compile(r"[*?\[{]")

#: Programs that print the files they are given, or copy them to another name.
PRINTS = frozenset(
    {
        "awk",
        "base64",
        "bat",
        "cat",
        "certutil",
        "column",
        "comm",
        "copy",
        "copy-item",
        "cp",
        "cut",
        "diff",
        "gc",
        "get-content",
        "head",
        "hexdump",
        "jq",
        "less",
        "more",
        "mv",
        "nl",
        "od",
        "openssl",
        "paste",
        "pr",
        "sed",
        "split",
        "rev",
        "sort",
        "strings",
        "tee",
        "tac",
        "tail",
        "tar",
        "type",
        "uniq",
        "xxd",
        "yq",
        "zip",
    }
)
GREPS = frozenset({"grep", "egrep", "fgrep"})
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
#: Options of the programs that print, whose value is no path.
_PRINT_VALUES = {
    "awk": _words("-F -v -f --field-separator --assign --file"),
    "cut": _words("-d -f -c -b --delimiter --fields --characters --bytes"),
    "head": _words("-n -c --lines --bytes"),
    "jq": _words("--arg --argjson --indent --tab -f --from-file"),
    "od": _words("-A -j -N -t -w"),
    "paste": _words("-d --delimiters"),
    "sed": _words("-e -f --expression --file"),
    "sort": _words("-k -t -S -T --key --field-separator --buffer-size"),
    "tail": _words("-n -c -s --lines --bytes --sleep-interval --pid"),
    "xxd": _words("-c -g -l -o -s"),
}
#: Their first word is what they do with a file, unless an option gave it.
_SCRIPT_FIRST = {
    "awk": {"-f", "--file"},
    "jq": {"-f", "--from-file"},
    "sed": {"-e", "-f", "--expression", "--file"},
    "yq": {"--from-file"},
}
#: Formatters print the file they were given, unless told to do something else.
_FORMATS_QUIETLY = _words("-c -l -w --check --list-different --write")
#: These start the program named after them.
_TOOL_RUNNERS = {
    "bunx": 0,
    "npx": 0,
    "npm": 1,
    "pnpm": 1,
    "yarn": 0,
}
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


def files_named(program: str, words: Sequence[str]) -> list[str]:
    """The words of a program that prints files which could be one of them: not its
    options, their values, nor the script ``sed`` and ``awk`` take first."""

    known = _PRINT_VALUES.get(program, frozenset())
    options, rest = _options(words, known)
    scripted = _SCRIPT_FIRST.get(program)
    if scripted is not None and not scripted & {name for name, _ in options}:
        rest = rest[1:]
    return rest


def changes_in_place(program: str, words: Sequence[str]) -> bool:
    """``sed -i`` changes the files it is given and prints nothing of them."""

    return program == "sed" and any(
        word.startswith(("-i", "--in-place")) for word in words
    )


def _found_files(words: Sequence[str]) -> _Read | None:
    """``find config -name '*.env' -exec cat {} +`` prints what it finds."""

    runs = [at for at, word in enumerate(words) if word in {"-exec", "-execdir"}]
    if not any(words[at + 1 : at + 2] and _prints(words[at + 1 :]) for at in runs):
        return None
    first = next((at for at, word in enumerate(words) if word[:1] in "-!("), len(words))
    names = [
        words[at + 1]
        for at, word in enumerate(words[:-1])
        if word in {"-name", "-iname"} and words[at - 1] not in {"!", "-not"}
    ]
    return _Read(list(words[:first]) or ["."], True, names)


def _prints(words: Sequence[str]) -> bool:
    name = re.split(r"[\\/]", words[0])[-1].lower().removesuffix(".exe")
    return name in PRINTS or name in GREPS or name in {"bash", "rg", "sh"}


def _formatter(program: str, words: Sequence[str]) -> _Read | None:
    """``npx prettier .env*`` prints the file, set out neatly."""

    words = list(words)
    if program in _TOOL_RUNNERS:
        if words[:1] in (["exec"], ["dlx"], ["x"]):
            words = words[1:]
        while words and words[0].startswith("-"):
            words.pop(0)
        if not words:
            return None
        program, words = words[0].lower(), words[1:]
    if program != "prettier" or _FORMATS_QUIETLY.intersection(words):
        return None
    return _Read([word for word in words if not word.startswith("-")], True)


def _read(item: SimpleCommand, program: str, words: Sequence[str]) -> _Read | None:
    """What one command reads that it does not name outright."""

    if program == "find":
        return _found_files(words)
    if program == "prettier" or program in _TOOL_RUNNERS:
        return _formatter(program, words)
    if program in GREPS:
        return _grep(words)
    if program == "rg":
        return _ripgrep(words, item.piped)
    if program == "findstr":
        return _findstr(words)
    if program in {"select-string", "sls"}:
        # Its switches take whole words; any of them may be the place it looks in.
        places = [word for word in words if not word.startswith("-")]
        if item.piped and not any(word.lower().startswith("-pa") for word in words):
            # ``Get-ChildItem -Recurse | Select-String x`` looks in all it is given.
            # Which of its words it looks for cannot be told, so any of them counts.
            return _Read(["."], True, patterns=places)
        return _Read(places)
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
    if program not in PRINTS:
        return None
    # What is read in with "<" is printed as a file named is.
    places += [target for operator, target in item.redirects if operator == "<"]
    options, _ = _options(words, frozenset())
    deep = any(name == "-r" or name.startswith("--rec") for name, _ in options)
    # An archive of a folder, written to the output, is everything in it.
    whole = program == "tar" and ("-" in words or "-O" in words)
    return _Read(places, whole or (program == "diff" and deep))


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


def files_git_shows(item: SimpleCommand) -> list[str]:
    """What ``git show HEAD:secrets.json`` and ``git log -L 1,3:secrets.json`` name
    after a colon."""

    program, words = program_of(item)
    if program != "git" or not _GIT_SHOWS.intersection(words[:1]):
        return []
    return [word.rpartition(":")[2] for word in words if ":" in word]


#: A name in the short form Windows also knows a file by: ``ENV~1`` is .env, and
#: ``CREDEN~1.JSO`` is credentials.json. A version (``left-pad@~1.2``) is not one.
_SHORT_NAME = re.compile(
    r"(?:^|[\\/:=])(?!(?:head|main|master|dev|develop)~\d+$)"
    r"[^\\/:=~\s*?]{0,7}[^\\/:=~\s*?@^]~\d{1,6}(?:\.[^\\/:~\s.]{0,3})?(?=$|[\\/:])",
    re.IGNORECASE,
)


def is_short_name(word: str) -> bool:
    return _SHORT_NAME.search(word) is not None


def spellings(word: str) -> list[str] | None:
    """Every name a word may stand for, or None if there are too many to tell.

    Bash drops a backslash it has no use for (``.en\\v``), and spells out what is in
    braces (``.en{v..v}``). Windows opens ``.env::$DATA`` as .env. An option may take
    the name after a sign: ``if=credentials.json``, ``@.netrc``.
    """

    ranged = spell_ranges(word)
    if ranged is None:
        return None
    names: list[str] = []
    for one in (*ranged, *(item.replace("\\", "") for item in ranged)):
        for spelled in expand_braces(one):
            names.append(spelled)
            if not re.search(r"\s", spelled):
                names += re.split(r"[:=,;@<>]", spelled)
    return list(dict.fromkeys(name for name in names if name))


def words_judged_as_paths(item: SimpleCommand) -> list[str]:
    """A command's arguments without what a search looks for: ``process.env`` in
    ``grep -rn process.env src`` is no file."""

    program, words = program_of(item)
    skipped = 0
    if program == "git" and words[:1] == ["grep"]:
        skipped = 1
    elif program not in GREPS and program != "rg":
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
    for item, folders in where_each_runs(parsed, workspace):
        program, words = program_of(item)
        if not program or item.written:
            continue
        read = _read(item, program, words)
        if read is None:
            continue
        if item.expands and any(map(is_decided_elsewhere, read.places)):
            # Files that something else names could be any of those here.
            read = replace(read, places=["."], deep=True, only=(), skips_hidden=False)
        elif item.fed and not changes_in_place(program, words):
            read = replace(read, places=["."], deep=True, only=(), skips_hidden=False)
        read.places = [
            name for place in read.places for name in spell_ranges(place) or ["*"]
        ]
        if not (read.deep or any(map(_WILD.search, read.places))):
            continue
        if secrets is None:
            secrets = secret_files(workspace)
        for secret in secrets:
            if any(
                _reaches(read, secret, folder, workspace) for folder in folders
            ) and _may_find(read.patterns, workspace / secret, read.any_case):
                return secret
    return None


#: How long a list of a workspace's secret files is good for. Making one means looking
#: through the whole workspace, and one command may need it several times.
_LIST_SECONDS = 15.0
_MAX_LISTS = 20
_lists: dict[str, tuple[float, list[str]]] = {}


def secret_files(workspace: Path) -> list[str]:
    """The files in a workspace that may hold secrets, those nearest the top first."""

    key, now = str(workspace), time.monotonic()
    listed = _lists.get(key)
    if listed is None or now - listed[0] > _LIST_SECONDS:
        if len(_lists) >= _MAX_LISTS:
            _lists.clear()
        listed = _lists[key] = (now, _secret_files(workspace))
    return listed[1]


def forget_secret_files(workspace: Path | str | None = None) -> None:
    """Something may have made one: look through the workspace again next time."""

    if workspace is None:
        _lists.clear()
    else:
        _lists.pop(str(Path(workspace)), None)


__all__ = [
    "GREPS",
    "PRINTS",
    "changes_in_place",
    "files_git_shows",
    "files_named",
    "forget_secret_files",
    "is_short_name",
    "printed_secret",
    "secret_files",
    "spellings",
    "words_judged_as_paths",
]
