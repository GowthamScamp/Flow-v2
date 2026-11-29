"""Reading long text a page at a time, as read_file does (tools/code/read_file.py).

A tool's output is shown to the model within a share of its context window
(``ToolContext.observation_chars``) and cut from the middle when it is longer,
which leaves a hole in what was read. A page here stops at a whole line within
that share instead, and says where the next read starts.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

DEFAULT_LINES = 400
MAX_LINES = 2_000
#: The most one read returns, whatever the window.
MAX_OUTPUT_CHARS = 200 * 1024 - 128
#: Room kept beside the lines for what the read says before and after them.
FOOTER_ROOM = 512
#: However small the window, a read shows at least this much.
MIN_PAGE_CHARS = 1_000
#: A rendered line longer than this is split, so a long paragraph is read on
#: across pages rather than cut.
WRAP_CHARS = 4_000


def page_room(observation_chars: int | None, used: int = 0) -> int:
    """How many characters of lines one read may show."""

    room = MAX_OUTPUT_CHARS - used
    if observation_chars is not None:
        room = min(room, observation_chars - FOOTER_ROOM - used)
    return max(MIN_PAGE_CHARS, room)


def _read_on(line: int) -> str:
    return f" For more, read with offset={line}."


def page_lines(
    lines: Sequence[str],
    *,
    offset: int,
    limit: int,
    room: int,
    number_base: int = 0,
    more: Callable[[int], str] = _read_on,
) -> str:
    """Lines ``offset`` to ``offset + limit - 1`` (1-based) within ``room``
    characters, then a note on what was left for the next read.

    ``number_base`` is added to the line numbers the note gives, for lines that
    start further into a file; ``more`` words the hint for the next offset.
    """

    total = len(lines)
    if not total:
        return "(empty)"
    if offset > total:
        return (
            f"[offset {offset + number_base} is past the end: there are "
            f"{total + number_base} lines.]"
        )
    shown: list[str] = []
    used = 0
    stopped: str | None = None
    for number in range(offset, min(total, offset + max(1, limit) - 1) + 1):
        line = lines[number - 1]
        cost = len(line) + 1
        if cost > room - used:
            if shown:
                stopped = "page"
            else:
                shown.append(line[:room])
                stopped = "cut"
            break
        shown.append(line)
        used += cost
    last = offset + len(shown) - 1
    hint = more(last + 1 + number_base) if last < total else ""
    first, final, count = offset + number_base, last + number_base, total + number_base
    body = "\n".join(shown)
    if stopped == "cut":
        return (
            f"{body}\n[line {final} is cut: it is longer than one read can show.{hint}]"
        )
    if stopped == "page":
        return f"{body}\n[lines {first}-{final} of {count}: no more fit at once.{hint}]"
    if last < total:
        return f"{body}\n[lines {first}-{final} of {count}.{hint}]"
    return body


def wrap_long(text: str, width: int = WRAP_CHARS) -> list[str]:
    """``text`` as lines of at most ``width`` characters, split at spaces
    where there are any."""

    out: list[str] = []
    for line in text.split("\n"):
        while len(line) > width:
            cut = line.rfind(" ", width // 2, width)
            if cut <= 0:
                cut = width
            out.append(line[:cut])
            line = line[cut:].lstrip(" ")
        out.append(line)
    return out


def int_arg(value: Any, fallback: int) -> int:
    """A whole number the model passed, or ``fallback`` for anything else."""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback


__all__ = [
    "DEFAULT_LINES",
    "MAX_LINES",
    "int_arg",
    "page_lines",
    "page_room",
    "wrap_long",
]
