"""The Markdown-style text office_write takes, one line at a time.

Each line is one thing: a heading, a list item, a table row, a quote or a
paragraph. That is simpler for a small model than Markdown's paragraph rules,
and it is the same text office_read gives back, so a file can be read,
changed and written again. ``**bold**``, ``*italic*`` and ``code`` spans are
read with the report renderer's inline parser (reports.py).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from ...reports import parse_inline

LineKind = Literal[
    "heading", "bullet", "number", "quote", "row", "rule", "text", "blank"
]


class ContentError(ValueError):
    """The content cannot be made into the file; the message says why."""


@dataclass(frozen=True)
class Line:
    kind: LineKind
    text: str = ""
    #: A heading's level (1-6), or a list item's depth (0 at the margin).
    level: int = 0
    #: A table row's cells.
    cells: tuple[str, ...] = ()


_HEADING = re.compile(r"(#{1,6})\s+(.*)")
_BULLET = re.compile(r"[-*+]\s+(.*)")
_NUMBER = re.compile(r"\d{1,9}[.)]\s+(.*)")
_RULE_CELL = re.compile(r":?-{1,}:?")
#: Characters no Office file can hold: control codes a terminal or a page left in
#: the text, and halves of an emoji. One of them used to fail the whole file.
_NOT_TEXT = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def clean(text: str) -> str:
    """``text`` without what a file's XML cannot hold."""

    return _NOT_TEXT.sub("", text)


def parse_lines(content: str) -> list[Line]:
    """Every line of ``content`` as what it is."""

    lines: list[Line] = []
    whole = clean(content.replace("\r\n", "\n").replace("\r", "\n"))
    for raw in whole.split("\n"):
        expanded = raw.expandtabs(4) if raw.startswith("\t") else raw
        stripped = expanded.strip()
        if not stripped:
            lines.append(Line("blank"))
            continue
        if stripped.startswith("```"):
            continue
        depth = (len(expanded) - len(expanded.lstrip(" "))) // 2
        if stripped.startswith("|"):
            cells = split_cells(stripped)
            if cells and all(_RULE_CELL.fullmatch(cell.strip()) for cell in cells):
                lines.append(Line("rule", cells=cells))
            else:
                lines.append(Line("row", cells=cells))
            continue
        heading = _HEADING.fullmatch(stripped)
        if heading:
            lines.append(
                Line("heading", heading.group(2).strip(), len(heading.group(1)))
            )
            continue
        bullet = _BULLET.fullmatch(stripped)
        if bullet:
            lines.append(Line("bullet", bullet.group(1).strip(), depth))
            continue
        number = _NUMBER.fullmatch(stripped)
        if number:
            lines.append(Line("number", number.group(1).strip(), depth))
            continue
        if stripped.startswith(">"):
            lines.append(Line("quote", stripped[1:].strip()))
            continue
        lines.append(Line("text", stripped))
    return lines


def split_cells(row: str) -> tuple[str, ...]:
    """The cells of ``| a | b |``; ``\\|`` is a pipe inside a cell."""

    text = row.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    cells: list[str] = []
    current: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and text[index + 1 : index + 2] == "|":
            current.append("|")
            index += 2
            continue
        if char == "|":
            cells.append("".join(current).strip())
            current = []
        else:
            current.append(char)
        index += 1
    cells.append("".join(current).strip())
    return tuple(cells)


def table_row(cells: list[str]) -> str:
    """One Markdown table row, as office_read writes it."""

    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


def table_rule(width: int) -> str:
    return "| " + " | ".join("---" for _ in range(max(1, width))) + " |"


def plain(text: str) -> str:
    """``text`` without its inline Markdown, for a title or a sheet name."""

    return "".join(span.text for span in parse_inline(text)).strip()


def one_line(text: str) -> str:
    """``text`` with every run of whitespace, line breaks too, as one space."""

    return " ".join(text.split())


__all__ = [
    "ContentError",
    "Line",
    "LineKind",
    "clean",
    "one_line",
    "parse_lines",
    "plain",
    "split_cells",
    "table_row",
    "table_rule",
]
