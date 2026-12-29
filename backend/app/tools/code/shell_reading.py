"""What a command line starts, once its shell has worked the line out.

``parse_command`` splits a line as it is written. A rule that stops there judges
``bash -c 'rm -rf ../x'`` as a ``bash``, ``r\\m`` as a program called ``m``, and
``f=.env; cat $f`` as a file called ``$f``. This follows the line further:

- a variable set in the same line, or gone through by a ``for`` loop, is put in;
- the command inside ``bash -c``, ``cmd /c``, ``powershell -Command`` and ``eval``
  is read as commands of the line;
- a program started by another one (``sudo``, ``timeout``, ``xargs``) is read too;
- a word with backslashes in it is read as Bash does as well: without them;
- a command that inline code gives to a shell (``node -e "execSync('...')"``) is
  read as well.

What it still cannot follow stays in the words, where ``is_decided_elsewhere`` finds
it, or makes the whole line ``opaque``. The caller asks about both.
"""

from __future__ import annotations

import functools
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field, replace
from itertools import count

from ...sandbox.shell import host_shell
from .shell_folders import GOES, program_of
from .shell_parse import ParsedCommand, SimpleCommand, parse_command

_MAX_DEPTH = 4
#: More values than this for one word, and it counts as decided elsewhere.
_MAX_VALUES = 40
_NAME = r"[A-Za-z_]\w*"
_ASSIGNED = re.compile(rf"^({_NAME})=(.*)$", re.DOTALL)
#: ``f+=x`` and ``f[0]=x`` set it too, to what is not followed here.
_CHANGED = re.compile(rf"^({_NAME})(?:\[[^\]]*\]\+?|\+)=")
_USED = re.compile(rf"\$(?:\{{({_NAME})\}}|({_NAME})(?!:))")
_CMD_USED = re.compile(rf"%({_NAME})%")
#: ``$x``, ``${x...}``, ``$1``, ``$@``, ``$()``, `````` and ``$'...'``: something other
#: than the line itself says what stands there.
_ELSEWHERE = re.compile(r"\$[\w{@*(]|``|\$''")
#: Between a variable and what PowerShell sets it to.
_SETS = (["="], ["+="], ["-="])
_CMD_ELSEWHERE = re.compile(r"%[\w~][^%\s]*%|%~?\w*[0-9]\b|![A-Za-z_]\w*!")

_POSIX_SHELLS = frozenset({"ash", "bash", "dash", "fish", "ksh", "sh", "zsh"})
_POWERSHELLS = frozenset({"powershell", "powershell_ise", "pwsh"})
_SHELLS = _POSIX_SHELLS | _POWERSHELLS | {"cmd"}
#: What these start runs in a container or on another computer.
_ELSEWHERE_RUNS = frozenset({"docker", "kubectl", "nerdctl", "podman", "ssh"})
#: These take what comes after them as a command of its own.
RUNNERS = frozenset(
    {
        "busybox",
        "chrt",
        "doas",
        "gsudo",
        "ionice",
        "nice",
        "parallel",
        "runas",
        "setsid",
        "start",
        "start-process",
        "saps",
        "stdbuf",
        "sudo",
        "timeout",
        "unbuffer",
        "watch",
        "winpty",
        "wsl",
        "xargs",
    }
)
#: These set the variables they name to something that is not in the line.
_READS_INTO = frozenset(
    {"getopts", "let", "mapfile", "printf", "read", "readarray", "select", "unset"}
)
_DECLARES = frozenset({"declare", "export", "local", "readonly", "set", "typeset"})
_POWERSHELL_VALUES = (
    "configurationname",
    "custompipename",
    "executionpolicy",
    "ep",
    "ex",
    "inputformat",
    "outputformat",
    "psconsolefile",
    "settingsfile",
    "version",
    "windowstyle",
    "workingdirectory",
    "wd",
)

#: A line that starts more programs than this is nobody's everyday work, and judging
#: each of them takes time.
MAX_COMMANDS = 500
MAX_WORDS = 20_000
TOO_LONG = "more commands in one line than can be judged"
ENCODED = "a command in code, which cannot be read"
UNSEEN = "a shell is given commands that are not in this line"


@dataclass
class _Known:
    """What the line itself says a variable is. None: something else decides it."""

    values: dict[str, list[str] | None] = field(
        default_factory=lambda: {"PWD": ["."], "pwd": ["."]}
    )

    def learn(self, name: str, values: Sequence[str] | None) -> None:
        """Every value it is ever given counts: which one holds cannot be told."""

        had = self.values.get(name, [])
        if name in {"PWD", "pwd"} or had is None or not values or "" in values:
            self.values[name] = None
            return
        both = list(dict.fromkeys([*had, *values]))
        self.values[name] = both if len(both) <= _MAX_VALUES else None


def is_decided_elsewhere(word: str, language: str = "") -> bool:
    """Whether something other than the line decides part of this word."""

    return _ELSEWHERE.search(word) is not None or (
        language == "cmd" and _CMD_ELSEWHERE.search(word) is not None
    )


def _put_in(word: str, known: _Known, language: str) -> list[str] | None:
    """The word with the values of its variables, or None if it stays as it is."""

    pattern = _CMD_USED if language == "cmd" else _USED
    waiting, done = [word], []
    while waiting:
        item = waiting.pop(0)
        for found in pattern.finditer(item):
            name = next(group for group in found.groups() if group)
            values = known.values.get(name)
            if values is not None:
                waiting += [
                    item[: found.start()] + value + item[found.end() :]
                    for value in values
                ]
                break
        else:
            done.append(item)
        if len(waiting) + len(done) > _MAX_VALUES:
            return None
    return None if done == [word] else done


def _learn(item: SimpleCommand, known: _Known) -> None:
    """Take note of what this command sets a variable to."""

    words = [word for word in item.words if word not in {"do", "then", "else", "{"}]
    if not words:
        return
    if words[0] == "for" and words[2:3] == ["in"]:
        given = [value for word in words[3:] for value in _counted(word)]
        sure = not any(is_decided_elsewhere(word) for word in given)
        known.learn(words[1], given if sure else None)
        return
    # PowerShell's ``$f = '.env'``.
    if re.fullmatch(rf"\${_NAME}", words[0]) and words[1:2] in _SETS:
        plain = (
            len(words) == 3 and words[1] == "=" and not is_decided_elsewhere(words[2])
        )
        known.learn(words[0][1:], words[2:] if plain else None)
        return
    if words[0].lower() in _READS_INTO:
        for word in words[1:]:
            if re.fullmatch(_NAME, word):
                known.learn(word, None)
        return
    declares = words[0].lower() in _DECLARES
    for word in words[1:] if declares else words:
        changed = _CHANGED.match(word)
        found = _ASSIGNED.match(word)
        if changed:
            known.learn(changed[1], None)
        elif found:
            # Empty it may be the start of a list: ``f=(...)``.
            value = found[2]
            sure = bool(value) and not is_decided_elsewhere(value, item.language)
            known.learn(found[1], [value] if sure else None)
        elif not declares:
            # In front of a program, and here is the program.
            return


def _counted(word: str) -> list[str]:
    """``{1..3}`` and ``{a..c}`` as Bash counts them; anything else as it is."""

    spelled = spell_ranges(word)
    return [word] if spelled is None else spelled


_RANGE = re.compile(r"\{([^{},.]*)\.\.([^{},.]*)\}")
#: With a step as well (``{a..z..2}``), or something else that has two dots in it.
_LIKE_A_RANGE = re.compile(r"\{[^{},]*\.\.[^{},]*\}")


def spell_ranges(word: str) -> list[str] | None:
    """Every word a range in braces stands for, or None if that is too many."""

    waiting, done = [word], []
    while waiting:
        item = waiting.pop(0)
        found = _RANGE.search(item)
        if found is None:
            if _LIKE_A_RANGE.search(item):
                return None
            done.append(item)
        else:
            values = _between(found[1], found[2])
            if values is None:
                return None
            waiting += [
                item[: found.start()] + value + item[found.end() :] for value in values
            ]
        if len(waiting) + len(done) > _MAX_VALUES:
            return None
    return done


def _between(first: str, last: str) -> list[str] | None:
    if first.isascii() and last.isascii():
        if first.isdigit() and last.isdigit() and len(first + last) < 12:
            low, high = int(first), int(last)
            wide = len(first) if first.startswith("0") else 0
            if abs(high - low) < _MAX_VALUES:
                way = 1 if high >= low else -1
                return [str(at).zfill(wide) for at in range(low, high + way, way)]
        elif len(first) == len(last) == 1:
            low, high = ord(first), ord(last)
            if abs(high - low) < _MAX_VALUES:
                way = 1 if high >= low else -1
                return [chr(at) for at in range(low, high + way, way)]
    return None


@dataclass
class _Inner:
    """A command found inside another one's arguments."""

    text: str
    #: Which of the arguments it was: from here, up to there (None: to the end).
    start: int
    stop: int | None = None
    language: str = ""
    #: Whether what it does to the shell (``cd``) lasts after it.
    lasts: bool = False


def _posix_inner(item: SimpleCommand, words: Sequence[str]) -> _Inner | str | None:
    for at, word in enumerate(words):
        if re.fullmatch(r"-[A-Za-z]*c[A-Za-z]*", word):
            rest = [
                (place, later)
                for place, later in enumerate(words[at + 1 :], start=at + 1)
                if not later.startswith(("-", "+"))
            ]
            if not rest:
                return UNSEEN
            return _Inner(rest[0][1], rest[0][0], rest[0][0] + 1)
    scripts = [word for word in words if not word.startswith(("-", "+"))]
    if not scripts and (
        item.piped or item.expands or any(sign[0] == "<" for sign, _ in item.redirects)
    ):
        return UNSEEN
    return None


def _cmd_inner(item: SimpleCommand, words: Sequence[str]) -> _Inner | str | None:
    for at, word in enumerate(words):
        found = re.match(r"^//?[ckr]", word, re.IGNORECASE)
        if found:
            text = " ".join([word[found.end() :], *words[at + 1 :]]).strip()
            # cmd's own way to take the meaning from a sign: ``d^el`` is del.
            return _Inner(text.replace("^", ""), at, language="cmd")
    return UNSEEN if item.piped or item.redirects else None


def _powershell_inner(item: SimpleCommand, words: Sequence[str]) -> _Inner | str | None:
    at = 0
    # ``Start-Process powershell -ArgumentList '-enc ...'`` gives several in one.
    words = [part for word in words for part in word.split(" ") if part]
    while at < len(words):
        word = words[at]
        # PowerShell takes the long dashes a text editor makes for a dash.
        if word[:1] not in "-/\u2013\u2014\u2015" or len(word) < 2:
            if word.lower().endswith(".ps1"):
                return None
            return _Inner(" ".join(words[at:]), 0, language="powershell")
        name = word.lstrip("-/\u2013\u2014\u2015").lower().split(":", 1)[0]
        if name in {"ec", "ea"} or (
            name and ("encodedcommand".startswith(name) or name.startswith("encodeda"))
        ):
            return ENCODED
        if "command".startswith(name) or name in {"commandwithargs", "cwa"}:
            rest = " ".join(words[at + 1 :])
            if rest in {"", "-"}:
                return UNSEEN
            return _Inner(rest, 0, language="powershell")
        if "file".startswith(name):
            return UNSEEN if words[at + 1 : at + 2] == ["-"] else None
        takes_value = len(name) > 1 and any(
            option.startswith(name) for option in _POWERSHELL_VALUES
        )
        at += 2 if takes_value or name in {"w", "v"} else 1
    return UNSEEN if item.piped or item.redirects else None


def _inner(item: SimpleCommand) -> _Inner | str | None:
    """The command inside this one's words, why it cannot be read, or None."""

    program, words = program_of(item)
    if program in _POSIX_SHELLS:
        return _posix_inner(item, words)
    if program == "cmd":
        return _cmd_inner(item, words)
    if program in _POWERSHELLS:
        return _powershell_inner(item, words)
    if program == "trap":
        script = next((word for word in words if not word.startswith("-")), "")
        return _Inner(script, 0, language=item.language, lasts=True) if script else None
    if program in {"npm", "npx"}:
        # Before the name of a tool: after it, ``-c`` is the tool's own.
        rest = words[1:] if words[:1] in (["exec"], ["x"]) else words
        for at, word in enumerate(rest):
            if word in {"-c", "--call"} and at + 1 < len(rest):
                return _Inner(rest[at + 1], len(words))
            if word.startswith("--call="):
                return _Inner(word.split("=", 1)[1], len(words))
            if not word.startswith("-"):
                break
        return None
    if program == "eval":
        return _Inner(" ".join(words), 0, language=item.language, lasts=True)
    if program in {"iex", "invoke-expression"}:
        if not words:
            return UNSEEN
        return _Inner(" ".join(words), 0, language="powershell", lasts=True)
    if program in {"source", "."} and item.expands and not words:
        return UNSEEN  # ``source <(...)``
    return None


def _started_by(item: SimpleCommand) -> list[SimpleCommand]:
    """The program a runner starts. Which of its words is the first one depends on
    its options, so each of the first few that could be is taken for it."""

    program, words = program_of(item)
    found: list[list[str]] = []
    # ``env -S 'cat x'`` and ``time -p cat x``: what is in front has options too.
    if program in RUNNERS or program.startswith("-"):
        starts = [at for at, word in enumerate(words) if not word.startswith("-")]
        found += [list(words[at:]) for at in starts[:4]]
    if program.startswith("-"):
        found += [word.split() for word in words if " " in word]
    elif program not in _ELSEWHERE_RUNS:
        # ``find . -exec bash -c '...'``, ``nice -n 5 sh -c '...'``.
        found += [
            list(words[at:])
            for at, word in enumerate(words[:-1])
            if (_named(word) in _SHELLS or _code_flag(_named(word)))
            and words[at + 1][:1] in {"-", "/"}
        ][:4]
    fed = item.fed or program in {"parallel", "xargs"}
    return [
        replace(item, words=inner, redirects=[], fed=fed, other_reading=True)
        for inner in found
    ]


def _named(word: str) -> str:
    return re.split(r"[\\/]", word)[-1].lower().removesuffix(".exe")


def _without_backslashes(item: SimpleCommand) -> SimpleCommand | None:
    """The command as Bash reads it: a backslash it has no use for goes."""

    words = [word.replace("\\", "") for word in item.words]
    return (
        replace(item, words=words, other_reading=True) if words != item.words else None
    )


class _Reader:
    def __init__(self, known: _Known) -> None:
        self.known = known
        self.numbers = count(1_000_000)
        self.opaque: str | None = None
        self.out: list[SimpleCommand] = []
        self.commands = 0
        self.words = 0
        #: Files this line writes a here-document to, by name, and the text.
        self.wrote: dict[str, str] = {}
        self.piped_text = ""

    def add(self, item: SimpleCommand) -> None:
        self.out.append(item)
        self.commands += 1
        self.words += len(item.words)

    def apart(self, item: SimpleCommand) -> SimpleCommand:
        """In a shell of its own, so a ``cd`` in it moves nothing after it."""

        return replace(item, shells=(*item.shells, next(self.numbers)))

    def read(self, commands: Sequence[SimpleCommand], depth: int) -> None:
        for item in commands:
            self.take(item, depth)

    def take(self, item: SimpleCommand, depth: int) -> None:
        if item.written:
            self.out.append(item)
            return
        if self.commands >= MAX_COMMANDS or self.words >= MAX_WORDS:
            self.opaque = self.opaque or TOO_LONG
            return
        item = self.given_text(self.filled(item))
        _learn(item, self.known)
        found = _inner(item)
        script = None if isinstance(found, _Inner) else self.script_run_by(item)
        if script is not None:
            found = _Inner(script, len(item.words))
        if isinstance(found, str):
            self.opaque = self.opaque or found
            found = None
        if found is not None:
            # Its words are judged as the commands they are, not as a path as well.
            words = program_of(item)[1]
            left = words[: found.start]
            left += words[found.stop :] if found.stop is not None else []
            before = item.words[: len(item.words) - len(words)]
            self.add(replace(item, words=[*before, *left]))
            self.inside(item, found, depth)
            return
        self.add(item)
        plain = _without_backslashes(item)
        if plain is not None and depth < _MAX_DEPTH:
            self.take(self.apart(plain), depth + 1)
        self.started(item, depth)

    def given_text(self, item: SimpleCommand) -> SimpleCommand:
        """Follow a here-document to who gets it: the file it is written to, the next
        program of a pipe, or an interpreter told to run that file."""

        piped, self.piped_text = self.piped_text, ""
        if item.piped and piped and not item.text:
            item = replace(item, text=piped)
        program, words = program_of(item)
        if item.text:
            targets = [name for sign, name in item.redirects if sign[:1] in ">&"]
            targets += words if program == "tee" else []
            for target in targets:
                self.wrote[_named(target)] = item.text
            if item.after == "|":
                self.piped_text = item.text
        elif _code_flag(program) is not None:
            for word in words:
                if _named(word) in self.wrote:
                    return replace(item, text=self.wrote[_named(word)])
        return item

    def script_run_by(self, item: SimpleCommand) -> str | None:
        """The text of a shell script that this line has just written and now runs."""

        program, words = program_of(item)
        if program in _POSIX_SHELLS or program in {"source", "."}:
            names = [word for word in words if not word.startswith("-")][:1]
        else:
            names = [word for word in item.words if _named(word) == program][:1]
        text = self.wrote.get(_named(names[0])) if names else None
        if text is None or re.match(r"#!.*(?:node|perl|php|python|ruby)", text):
            return None
        return text

    def started(self, item: SimpleCommand, depth: int) -> None:
        if depth < _MAX_DEPTH:
            for inner in _started_by(item):
                self.take(self.apart(inner), depth + 1)
            for text, given in _commands_in(item):
                if given or _may_be_a_command(text):
                    self.inside(item, _Inner(text, 0), depth, other_reading=True)

    def inside(
        self,
        item: SimpleCommand,
        found: _Inner,
        depth: int,
        *,
        other_reading: bool = False,
    ) -> None:
        if depth >= _MAX_DEPTH:
            self.opaque = self.opaque or "shells nested too deeply"
            return
        parsed = parse_command(found.text)
        self.opaque = self.opaque or parsed.opaque
        around = item.shells if found.lasts else (*item.shells, next(self.numbers))
        for at, inner in enumerate(parsed.commands):
            shells = (
                (*around, next(self.numbers), *inner.shells) if inner.shells else around
            )
            self.take(
                replace(
                    inner,
                    shells=shells,
                    language=found.language,
                    piped=inner.piped or (at == 0 and item.piped),
                    fed=item.fed,
                    other_reading=other_reading,
                ),
                depth + 1,
            )

    def filled(self, item: SimpleCommand) -> SimpleCommand:
        """The command with every variable this line sets put in."""

        if not item.expands and item.language != "cmd":
            return item
        names = [at for at, word in enumerate(item.words) if not _ASSIGNED.match(word)]
        program = names[0] if names else -1
        goes = program_of(item)[0] in GOES
        words: list[str] = []
        for at, word in enumerate(item.words):
            spelled = _put_in(word, self.known, item.language)
            if spelled is None or (at < program and len(spelled) > 1):
                words.append(word)
            elif at == program or goes:
                # What a program is set to may bring its own arguments. One of
                # several cannot be told, and is left for the caller to ask about.
                if len(spelled) > 1 or item.words[at + 1 : at + 2] in _SETS:
                    words.append(word)
                else:
                    words += spelled[0].split() if at == program else spelled
            else:
                # Unquoted, a value with spaces is several words, and how it was
                # quoted is gone: both ways to read it count.
                words += spelled
                words += [part for one in spelled if " " in one for part in one.split()]
        redirects = [
            (sign, spelled)
            for sign, target in item.redirects
            for spelled in _put_in(target, self.known, item.language) or [target]
        ]
        return replace(item, words=words, redirects=redirects)


@functools.lru_cache(maxsize=64)
def read_command(text: str) -> ParsedCommand:
    """Every command ``text`` starts, those inside other commands included. Several
    rules ask about the same line, and none of them changes what it is given."""

    parsed = parse_command(text)
    known = _Known()
    # Twice: a loop comes back to a command after what follows it has set a variable.
    _Reader(known).read(parsed.commands, 0)
    reader = _Reader(known)
    reader.opaque = parsed.opaque
    reader.read(parsed.commands, 0)
    return ParsedCommand(reader.out, reader.opaque)


#: ``/bin/c?t`` is worked out by the shell, and so is ``{cat,.env}``.
_WILD_PROGRAM = re.compile(r"[*?\[]|\{[^{}]*(?:,|\.\.)[^{}]*\}")


def starts_the_unknown(item: SimpleCommand) -> bool:
    """Whether a variable, or a wildcard, decides which program this is."""

    program, _ = program_of(item)
    words = [word for word in item.words if word not in {"{", "do", "then", "else"}]
    while words and _ASSIGNED.match(words[0]):
        words.pop(0)
    if not words or not program or words[1:2] in _SETS:
        return False
    first = words[0]
    if program in {"[", "[["}:
        return False
    wild = _WILD_PROGRAM.search(first) is not None
    if not item.expands and not wild and item.language != "cmd":
        return False
    powershell = item.language == "powershell" or (
        not item.language and host_shell().kind == "powershell"
    )
    if powershell and item.before != "&":
        # There a line may start with a value, which starts nothing.
        return False
    return wild or is_decided_elsewhere(first, item.language)


#: How each interpreter is given code in the line itself.
_CODE_FLAGS = {
    "bun": re.compile(r"-(e|-eval|p|-print)"),
    "deno": re.compile(r"eval"),
    "ipython": re.compile(r"-\w*c"),
    "node": re.compile(r"-(\w*[ep]|-eval|-print)"),
    "perl": re.compile(r"-\w*[eE]"),
    "php": re.compile(r"-r"),
    "py": re.compile(r"-\w*c"),
    "python": re.compile(r"-\w*c"),
    "pythonw": re.compile(r"-\w*c"),
    "ruby": re.compile(r"-\w*e"),
    "ts-node": re.compile(r"-(\w*[ep]|-eval|-print)"),
    "tsx": re.compile(r"-(\w*[ep]|-eval|-print)"),
}


def _code_flag(program: str) -> re.Pattern[str] | None:
    # ``python3.12`` is python.
    return _CODE_FLAGS.get(re.sub(r"[\d.]+$", "", program))


def code_in(item: SimpleCommand) -> list[str]:
    """The code one command gives an interpreter: ``python -c '...'``, or in a
    here-document."""

    program, words = program_of(item)
    flag = _code_flag(program)
    if flag is None or item.written:
        return []
    found = [item.text] if item.text else []
    for at, word in enumerate(words):
        if flag.fullmatch(word):
            found += words[at + 1 : at + 2]
        elif word.startswith(("--eval=", "--print=")):
            found.append(word.split("=", 1)[1])
    return found


#: What starts another program, in the languages above.
_STARTS_A_PROGRAM = (
    r"\b(?:system|popen\w*|exec\w*|spawn\w*|subprocess|check_(?:call|output)"
    r"|get(?:status)?output|shell_exec|passthru|proc_open|create_subprocess\w*)\b"
)
_STARTS = re.compile(_STARTS_A_PROGRAM, re.IGNORECASE)
#: The first argument of one of those is a command, whatever it looks like.
_GIVEN = re.compile(rf"{_STARTS_A_PROGRAM}[\w.]*\s*\(\s*[fru]{{0,2}}$", re.IGNORECASE)
_TEXT_IN_CODE = re.compile(
    r"""([bfru]{0,2})(["'`])((?:\\.|(?!\2)[^\\\n]){1,2000})\2""", re.IGNORECASE
)
_MAX_TEXTS = 50
#: These languages give a shell what stands in backticks, with no word that says so.
#: Perl's ``qx(…)`` and Ruby's ``%x(…)`` say it, and end with the sign they began with.
_TICKS = r"`([^`]{1,2000})`"
_SIGNS = {"(": ")", "[": "]", "{": "}", "<": ">"} | {sign: sign for sign in "/|!#'"}
_SIGNED = "|".join(
    f"{re.escape(first)}([^{re.escape(last)}]{{1,2000}})"
    for first, last in _SIGNS.items()
)
_SHELL_QUOTES = {
    "perl": re.compile(rf"{_TICKS}|\bqx\s*(?:{_SIGNED})"),
    "php": re.compile(_TICKS),
    "ruby": re.compile(rf"{_TICKS}|%x(?:{_SIGNED})"),
}
#: What the code itself puts in a string, or after it: ``'rm -rf %s' % d``,
#: ``'rm -rf {}'.format(d)`` and ``'rm -rf ' + d``.
_PUT_IN = (
    (re.compile(r"\s*%\s*[\w(]"), re.compile(r"%\w")),
    (re.compile(r"\s*\.\s*format\("), re.compile(r"\{[^{}]*\}")),
    (re.compile(r"\s*(?:\+|\.\s*\$)"), re.compile(r"\Z")),
)
_DECIDED = "${decided}"


def _may_be_a_command(text: str) -> bool:
    """Whether a string that may only be text reads as a command. ``[1/3] Building`` and
    ``Done? Yes`` name no program (B-332)."""

    parsed = parse_command(text)
    return parsed.opaque is None and not any(
        map(starts_the_unknown, parsed.commands[:1])
    )


def _commands_in(item: SimpleCommand) -> list[tuple[str, bool]]:
    """What the strings of inline code could start, when the code starts programs at
    all, and whether each is certainly one: ``cmd = 'rm -rf x'`` may be used later.

    A name alone, or a list of words, is judged where the paths in strings are.
    """

    found: list[tuple[str, bool]] = []
    quotes = _SHELL_QUOTES.get(program_of(item)[0])
    for code in code_in(item):
        if quotes is not None:
            for quote in quotes.finditer(code):
                # Ruby's ``#{folder}``: the code decides that part.
                command = next(filter(None, quote.groups()))
                found.append((re.sub(r"#\{[^{}]*\}", _DECIDED, command), True))
        if not _STARTS.search(code):
            continue
        for text in _TEXT_IN_CODE.finditer(code):
            # As the code reads it: ``\\\\`` is one backslash, and ``\\'`` a quote.
            command = re.sub(r"\\([\\\"'`])", r"\1", text[3]).strip()
            if "f" in text[1].lower():
                # Python's ``f"rm -rf {folder}"``: the code decides that part.
                command = re.sub(r"(?<!\{)\{[^{}]+\}(?!\})", _DECIDED, command)
            before = code[max(0, text.start() - 60) : text.start()]
            given = _GIVEN.search(before) is not None
            if given:
                after = code[text.end() : text.end() + 20]
                for follows, place in _PUT_IN:
                    if follows.match(after):
                        end = " " if text[3].endswith(" ") else ""
                        command = place.sub(lambda _: _DECIDED, command + end)
            if " " in command:
                found.append((command, given))
    return found[:_MAX_TEXTS]


def commands_as_code(parsed: ParsedCommand) -> Iterator[str]:
    """All the code a line gives to interpreters."""

    for item in parsed.commands:
        yield from code_in(item)


__all__ = [
    "RUNNERS",
    "code_in",
    "commands_as_code",
    "is_decided_elsewhere",
    "read_command",
    "spell_ranges",
    "starts_the_unknown",
]
