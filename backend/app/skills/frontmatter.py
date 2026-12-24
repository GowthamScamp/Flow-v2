"""A small, strict reader for the YAML front matter at the top of a SKILL.md.

PyYAML is in the lock only as another package's dependency and has no type
stubs here, and a full YAML loader is more than a skill header needs: anchors
and aliases can expand a few lines into gigabytes, tags build objects, and
YAML 1.1 turns ``name: no`` into ``False``. Skill headers are flat ``key: value``
pairs, so this reads exactly that and refuses anything it is not sure of,
rather than guessing. Nothing here ever runs, imports or evaluates a skill's
text.

What it reads, between a first line of ``---`` and the next line of ``---``:

* ``key: value`` at the start of a line. A value is a plain string (which may
  carry on over more-indented lines, folded into one line as YAML does), a
  ``"double"`` or ``'single'`` quoted string ending on its own line, a ``|``
  or ``>`` block scalar (with ``-`` or ``+`` chomping, no indent digit), a
  one-line ``[a, b]`` list, a ``- item`` list on the lines below, or one level
  of indented ``key: value`` pairs (for ``metadata``).
* ``#`` comments and blank lines.
* Values stay strings: ``yes``, ``1.0`` and ``2024-01-01`` are not converted.
  An empty value, ``~`` or ``null`` is "no value".

What it refuses: tabs for indentation, anchors, aliases, tags, flow mappings,
quoted strings over several lines, nesting deeper than one level, repeated keys
and lines that are not ``key: value``. One deliberate leniency: a top-level
plain value may contain ``: `` (``description: Use when: the user asks``),
which strict YAML rejects but which is common in skill descriptions and has one
reading here, because only the first colon on a top-level line ends the key.
Inside a list or a nested map, ``: `` is refused, since there it would usually
mean a map this reader does not support.

A key Flow does not use (``model``, ``hooks`` and so on, which other tools add)
is read on a best-effort basis: if its value is beyond this reader, the key is
left out instead of failing the whole skill. The keys in ``STRICT_KEYS`` must
parse.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: One front-matter value: a string, a list of strings, a flat map of strings,
#: or None for a key written with no value.
FrontValue = str | list[str] | dict[str, str] | None

#: The keys Flow reads. A value it cannot parse for one of these is an error;
#: for any other key, the key is skipped.
STRICT_KEYS = frozenset({"name", "description", "license", "allowed-tools", "metadata"})

#: How far into the file the closing ``---`` may be. A description is at most
#: 1,024 characters, so a header longer than this is not a skill header.
MAX_FRONT_MATTER_CHARS = 64 * 1024

#: The value is taken as it stands and trimmed afterwards. Trimming it in the
#: pattern made one long line of spaces, in a folder anyone may have written, take
#: minutes to read, with everything else in Flow waiting.
_KEY = re.compile(r"([A-Za-z0-9_][A-Za-z0-9_.-]*)[ \t]*:(?:[ \t](.*))?$")
_BLOCK_HEADER = re.compile(r"([|>])([+-]?)")
#: Characters YAML does not let a plain value start with, other than the ones
#: handled on their own (quotes, ``[``, ``|``, ``>``, ``#``).
_UNSUPPORTED_START = frozenset("&*!%@`{},]?:-")
_NULL_WORDS = frozenset({"~", "null", "Null", "NULL"})
_ESCAPES = {
    "\\": "\\",
    '"': '"',
    "/": "/",
    " ": " ",
    "\t": "\t",
    "0": "\0",
    "a": "\a",
    "b": "\b",
    "t": "\t",
    "n": "\n",
    "v": "\v",
    "f": "\f",
    "r": "\r",
    "e": "\x1b",
}
_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}
_HEX = re.compile(r"[0-9A-Fa-f]+")


def _raw_value(match: re.Match[str]) -> str:
    return (match.group(2) or "").strip(" \t")


class FrontMatterError(ValueError):
    """The front matter is missing or uses something this reader does not."""


@dataclass(frozen=True)
class FrontMatter:
    """A parsed SKILL.md: its header fields and the Markdown after them."""

    fields: dict[str, FrontValue]
    body: str
    #: Where ``body`` starts in the text that was parsed (after the byte-order
    #: mark is dropped and newlines are normalised), so a later read of the
    #: file can carry on from a given point.
    body_offset: int


def normalise_newlines(text: str) -> str:
    """One newline convention, so offsets agree however the file was saved."""

    return text.replace("\r\n", "\n").replace("\r", "\n")


def parse_front_matter(text: str) -> FrontMatter:
    """Read the header of a SKILL.md's text; raise FrontMatterError if it is bad."""

    text = normalise_newlines(text.removeprefix("\ufeff"))
    lines, body_offset = _split(text)
    return FrontMatter(_parse_lines(lines), text[body_offset:], body_offset)


def _split(text: str) -> tuple[list[str], int]:
    """The header's lines and the offset where the body begins."""

    first, newline, _ = text.partition("\n")
    if first.rstrip(" \t") != "---":
        raise FrontMatterError("SKILL.md does not start with a --- front matter line")
    lines: list[str] = []
    at = len(first) + 1
    while newline and at <= len(text):
        end = text.find("\n", at)
        line = text[at:] if end == -1 else text[at:end]
        following = len(text) if end == -1 else end + 1
        if line.rstrip(" \t") == "---":
            return lines, following
        if following > MAX_FRONT_MATTER_CHARS:
            raise FrontMatterError(
                "the front matter does not end within its first 64 KB"
            )
        lines.append(line)
        if end == -1:
            break
        at = following
    raise FrontMatterError("the front matter has no closing --- line")


def _parse_lines(lines: list[str]) -> dict[str, FrontValue]:
    fields: dict[str, FrontValue] = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        number = i + 2  # the opening --- is line 1
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        if line[0] in " \t":
            raise FrontMatterError(f"line {number}: unexpected indentation")
        match = _KEY.match(line)
        if match is None:
            raise FrontMatterError(f"line {number}: expected 'key: value'")
        key, raw = match.group(1), _strip_comment(_raw_value(match))
        if key in fields or (key in STRICT_KEYS and key in _seen(lines, i)):
            raise FrontMatterError(f"line {number}: '{key}' is given twice")
        end = i + 1
        while end < len(lines) and _belongs_to_value(lines[end], raw):
            end += 1
        try:
            fields[key] = _value(raw, lines[i + 1 : end], number)
        except FrontMatterError:
            if key in STRICT_KEYS:
                raise
        i = end
    return fields


def _seen(lines: list[str], before: int) -> set[str]:
    """Keys started at the left margin above line ``before``.

    A best-effort key that failed to parse is not in ``fields``, but a strict
    key must still not be allowed to appear twice around it.
    """

    keys: set[str] = set()
    for line in lines[:before]:
        match = _KEY.match(line) if line[:1] not in {"", " ", "\t", "#"} else None
        if match is not None:
            keys.add(match.group(1))
    return keys


def _belongs_to_value(line: str, raw: str) -> bool:
    """Whether ``line`` is part of the value that started on a line above.

    Indented and blank lines are. So is a ``- item`` at the left margin under a
    key with nothing after its colon, which YAML allows for a list.
    """

    if not line.strip() or line[0] in " \t":
        return True
    return raw == "" and (line.rstrip() == "-" or line.startswith("- "))


def _strip_comment(raw: str) -> str:
    """A plain value up to an unquoted `` #`` comment.

    Quoted strings and ``[lists]`` are left whole: a ``#`` inside their quotes is
    text, and their own readers check what follows the closing character.
    """

    if raw[:1] in {'"', "'", "["}:
        return raw
    if raw.startswith("#"):
        return ""
    cuts = [at for at in (raw.find(" #"), raw.find("\t#")) if at != -1]
    return (raw[: min(cuts)] if cuts else raw).rstrip()


def _value(raw: str, block: list[str], number: int) -> FrontValue:
    for offset, line in enumerate(block, start=1):
        lead = line[: len(line) - len(line.lstrip(" \t"))]
        if "\t" in lead and line.strip():
            raise FrontMatterError(
                f"line {number + offset}: a tab is used for indentation"
            )
    content = [line for line in block if line.strip()]
    if raw == "":
        if not content:
            return None
        first = content[0].lstrip(" ")
        if first.rstrip() == "-" or first.startswith("- "):
            return _block_list(block, number)
        return _block_map(block, number)
    if raw[0] in "|>":
        return _block_scalar(raw, block, number)
    if raw[0] in {'"', "'", "["} or raw in _NULL_WORDS:
        if content:
            raise FrontMatterError(
                f"line {number}: this value must end on its own line; indented "
                "lines after it are not supported"
            )
        if raw in _NULL_WORDS:
            return None
        if raw[0] == "[":
            return _flow_list(raw, number)
        return _quoted(raw, number)
    if raw[0] in _UNSUPPORTED_START:
        raise FrontMatterError(
            f"line {number}: a value starting with {raw[0]!r} is not supported "
            "(anchors, aliases, tags and flow mappings are not read); quote it"
        )
    return _plain(raw, block, number)


def _plain(raw: str, block: list[str], number: int) -> str:
    """A plain value, with any more-indented lines after it folded in."""

    text = raw
    blanks = 0
    for offset, line in enumerate(block, start=1):
        stripped = line.strip()
        if not stripped:
            blanks += 1
            continue
        if stripped.startswith("#"):
            raise FrontMatterError(
                f"line {number + offset}: a comment inside a value; quote the value "
                "or move the comment"
            )
        text += ("\n" * blanks if blanks else " ") + _strip_comment(stripped)
        blanks = 0
    return text


def _block_scalar(raw: str, block: list[str], number: int) -> str:
    header = _BLOCK_HEADER.fullmatch(raw)
    if header is None:
        raise FrontMatterError(
            f"line {number}: only |, |-, |+, >, >- and >+ block scalars are supported"
        )
    style, chomp = header.group(1), header.group(2)
    indent: int | None = None
    lines: list[str] = []
    for offset, line in enumerate(block, start=1):
        if not line.strip():
            lines.append("")
            continue
        lead = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = lead
        elif lead < indent:
            raise FrontMatterError(
                f"line {number + offset}: less indented than the start of the block"
            )
        lines.append(line[indent:])
    trailing = 0
    while lines and lines[-1] == "":
        lines.pop()
        trailing += 1
    text = "\n".join(lines) if style == "|" else _fold(lines)
    if not text or chomp == "-":
        return text
    return text + "\n" * (trailing + 1 if chomp == "+" else 1)


def _fold(lines: list[str]) -> str:
    """YAML's folded style: line breaks become spaces, blank lines newlines.

    Lines indented further than the block keep their line breaks, as YAML says.
    """

    out = ""
    previous: str | None = None
    blanks = 0
    for line in lines:
        if line == "":
            blanks += 1
            continue
        if previous is None:
            out = "\n" * blanks + line
        elif line[0] == " " or previous[0] == " ":
            out += "\n" * (blanks + 1) + line
        else:
            out += ("\n" * blanks if blanks else " ") + line
        previous = line
        blanks = 0
    return out


def _quoted(raw: str, number: int) -> str:
    """A quoted string that ends on its line, followed by nothing or a comment."""

    text, rest = _read_quoted(raw, number)
    if rest.strip() and not re.match(r"[ \t]+#", rest):
        raise FrontMatterError(
            f"line {number}: unexpected text after a quoted value: {rest.strip()!r}"
        )
    return text


def _read_quoted(raw: str, number: int) -> tuple[str, str]:
    """The string a quote at ``raw[0]`` opens, and the text after it closes."""

    quote = raw[0]
    out: list[str] = []
    i = 1
    while i < len(raw):
        char = raw[i]
        if char == quote:
            if quote == "'" and raw[i + 1 : i + 2] == "'":
                out.append("'")
                i += 2
                continue
            return "".join(out), raw[i + 1 :]
        if char != "\\" or quote == "'":
            out.append(char)
            i += 1
            continue
        code = raw[i + 1 : i + 2]
        if code in _ESCAPES:
            out.append(_ESCAPES[code])
            i += 2
            continue
        width = _HEX_ESCAPES.get(code, 0)
        digits = raw[i + 2 : i + 2 + width]
        point = int(digits, 16) if width and _HEX.fullmatch(digits) else -1
        if len(digits) != width or point < 0 or point > 0x10FFFF:
            raise FrontMatterError(f"line {number}: unsupported escape \\{code}")
        if 0xD800 <= point <= 0xDFFF:
            raise FrontMatterError(f"line {number}: escape names a lone surrogate")
        out.append(chr(point))
        i += 2 + width
    raise FrontMatterError(
        f"line {number}: a quoted value must end on the line it starts on"
    )


def _item(text: str, number: int) -> str:
    """One list item or nested map value: a string, with no nesting inside."""

    text = _strip_comment(text.strip())
    if not text:
        raise FrontMatterError(f"line {number}: an empty item")
    if text[0] in {'"', "'"}:
        return _quoted(text, number)
    if text[0] in _UNSUPPORTED_START or text[0] in "[|>" or ": " in text + " ":
        raise FrontMatterError(
            f"line {number}: nested values deeper than one level are not supported; "
            "quote the item"
        )
    return text


def _flow_list(raw: str, number: int) -> list[str]:
    """A one-line ``[a, "b", 'c']`` list of strings."""

    items: list[str] = []
    current = ""
    i = 1
    while i < len(raw):
        char = raw[i]
        if char in {'"', "'"} and not current.strip():
            _, rest = _read_quoted(raw[i:], number)
            consumed = len(raw) - i - len(rest)
            current += raw[i : i + consumed]
            i += consumed
            continue
        if char in "[{":
            raise FrontMatterError(f"line {number}: nested lists are not supported")
        if char == ",":
            items.append(_item(current, number))
            current = ""
        elif char == "]":
            rest = raw[i + 1 :]
            if rest.strip() and not re.match(r"[ \t]+#", rest):
                raise FrontMatterError(
                    f"line {number}: unexpected text after a list: {rest.strip()!r}"
                )
            if current.strip():
                items.append(_item(current, number))
            elif items:
                raise FrontMatterError(f"line {number}: an empty item")
            return items
        else:
            current += char
        i += 1
    raise FrontMatterError(f"line {number}: a [list] must end on the line it starts on")


def _block_list(block: list[str], number: int) -> list[str]:
    items: list[str] = []
    indent: int | None = None
    for offset, line in enumerate(block, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = lead
        if lead != indent or not (stripped == "-" or stripped.startswith("- ")):
            raise FrontMatterError(
                f"line {number + offset}: expected a '- item' line at the list's "
                "indentation"
            )
        items.append(_item(stripped[1:], number + offset))
    return items


def _block_map(block: list[str], number: int) -> dict[str, str]:
    values: dict[str, str] = {}
    indent: int | None = None
    for offset, line in enumerate(block, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        lead = len(line) - len(line.lstrip(" "))
        if indent is None:
            indent = lead
        match = _KEY.fullmatch(stripped)
        if lead != indent or match is None:
            raise FrontMatterError(
                f"line {number + offset}: expected 'key: value' at the map's "
                "indentation (nesting deeper than one level is not supported)"
            )
        key, raw = match.group(1), _raw_value(match)
        if key in values:
            raise FrontMatterError(f"line {number + offset}: '{key}' is given twice")
        if _strip_comment(raw) == "":
            raise FrontMatterError(
                f"line {number + offset}: '{key}' has no value (nesting deeper than "
                "one level is not supported)"
            )
        values[key] = _item(raw, number + offset)
    return values


__all__ = [
    "MAX_FRONT_MATTER_CHARS",
    "STRICT_KEYS",
    "FrontMatter",
    "FrontMatterError",
    "FrontValue",
    "normalise_newlines",
    "parse_front_matter",
]
