"""Finding the text an edit means when it is not exactly what the file says.

Small models get whitespace wrong far more often than they get code wrong: a re-read
and a retry costs two steps and thousands of tokens for a space. Each step down this
ladder is tried only if the one above found nothing, and every step needs exactly one
place: a guess between two places is worse than asking.

    exact -> trailing spaces -> indentation -> closely similar (unique, 0.9 or above)

When nothing fits, the model gets the closest real text with its line numbers, which
is what it would otherwise spend a step reading. The change still goes through the
same review, so the person sees what was really matched.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher

#: How similar text must be for an edit to go ahead on it.
FUZZY_MINIMUM = 0.9
#: How clearly it must beat the next best place.
FUZZY_LEAD = 0.05
#: Too short to tell a typo from a different line.
FUZZY_MIN_CHARS = 20
#: How similar text must be to be worth showing as a hint.
HINT_MINIMUM = 0.4
#: Past these, comparing every window is too slow for what it gives.
_MAX_FILE_LINES = 5_000
_MAX_OLD_LINES = 120
_MAX_HINT_LINES = 12
_MAX_LISTED = 5


@dataclass(frozen=True)
class Found:
    """Where the edit applies, in characters, and the text that goes there."""

    start: int
    end: int
    replacement: str
    how: str


@dataclass(frozen=True)
class Missed:
    """Why no place was chosen, and what to do about it."""

    hint: str


def _offsets(lines: list[str]) -> list[int]:
    """Where each line starts in the text it was split from."""

    starts: list[int] = []
    position = 0
    for line in lines:
        starts.append(position)
        position += len(line) + 1
    return starts


def _indent(line: str) -> str:
    return line[: len(line) - len(line.lstrip())]


def _trimmed(text: str) -> str:
    return "\n".join(line.rstrip() for line in text.split("\n"))


def _windows(lines: list[str], size: int) -> Iterator[int]:
    return iter(range(len(lines) - size + 1))


def _places(
    lines: list[str], wanted: list[str], same: Callable[[str, str], bool]
) -> list[int]:
    return [
        first
        for first in _windows(lines, len(wanted))
        if all(same(lines[first + i], line) for i, line in enumerate(wanted))
    ]


def _reindented(
    lines: list[str], wanted: list[str], new_lines: list[str]
) -> list[str] | None:
    """``new_lines`` moved to where the text really sits, or None if it cannot be.

    The whole block has to be off by one amount. Lines that are each off by something
    else are not the same code in Python, whatever they look like.
    """

    pairs = [
        (have, want) for have, want in zip(lines, wanted, strict=True) if want.strip()
    ]
    if not pairs:
        return None
    file_indent = _indent(pairs[0][0])
    old_indent = _indent(pairs[0][1])
    for have, want in pairs:
        if not want.startswith(old_indent):
            return None
        if have.rstrip() != file_indent + want[len(old_indent) :].rstrip():
            return None
    moved: list[str] = []
    for line in new_lines:
        if not line.strip():
            moved.append(line)
        elif line.startswith(old_indent):
            moved.append(file_indent + line[len(old_indent) :])
        else:
            moved.append(file_indent + line.lstrip())
    return moved


def _numbered(lines: list[str], first: int, count: int) -> str:
    shown = lines[first : first + min(count, _MAX_HINT_LINES)]
    text = "\n".join(f"{first + i + 1}\t{line}" for i, line in enumerate(shown))
    if count > _MAX_HINT_LINES:
        text += f"\n(and {count - _MAX_HINT_LINES} more lines)"
    return text


def _scored(lines: list[str], wanted: list[str]) -> list[tuple[float, int]]:
    """Each window's similarity to ``wanted``, best first. Spacing does not count."""

    size = len(wanted)
    target = "\n".join(line.strip() for line in wanted)
    matcher = SequenceMatcher(None, autojunk=False)
    matcher.set_seq2(target)
    scored: list[tuple[float, int]] = []
    for first in _windows(lines, size):
        matcher.set_seq1(
            "\n".join(line.strip() for line in lines[first : first + size])
        )
        if matcher.real_quick_ratio() < HINT_MINIMUM:
            continue
        if matcher.quick_ratio() < HINT_MINIMUM:
            continue
        ratio = matcher.ratio()
        if ratio >= HINT_MINIMUM:
            scored.append((ratio, first))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return scored


def _elsewhere(scored: list[tuple[float, int]], first: int, size: int) -> float:
    """The best score that does not overlap the window at ``first``."""

    for score, other in scored:
        if abs(other - first) >= size:
            return score
    return 0.0


def _line_list(places: list[int]) -> str:
    shown = ", ".join(str(place + 1) for place in places[:_MAX_LISTED])
    more = len(places) - _MAX_LISTED
    return f"{shown} and {more} more" if more > 0 else shown


def lines_of(content: str, old: str) -> list[int]:
    """The 1-based line each exact occurrence of ``old`` starts on."""

    found: list[int] = []
    position = content.find(old)
    while position >= 0:
        found.append(content.count("\n", 0, position))
        position = content.find(old, position + max(1, len(old)))
    return found


def several_places(content: str, old: str) -> str:
    """Says where the text is, so the next try can add what tells them apart."""

    places = lines_of(content, old)
    return f"It appears {len(places)} times, at lines {_line_list(places)}."


def locate(content: str, old: str, new: str) -> Found | Missed:
    """The one place ``old`` means in ``content``, when it is not there exactly."""

    wanted_text = old.replace("\r\n", "\n").strip("\n")
    new_text = new.replace("\r\n", "\n")
    if old.startswith("\n") and new_text.startswith("\n"):
        new_text = new_text[1:]
    if old.endswith("\n") and new_text.endswith("\n"):
        new_text = new_text[:-1]
    if not wanted_text.strip():
        return Missed(
            "It holds only whitespace, which says nothing about where to edit."
        )

    lines = content.split("\n")
    starts = _offsets(lines)
    wanted = wanted_text.split("\n")
    size = len(wanted)
    if size > len(lines):
        return Missed("It is longer than the file, so read the file again.")

    def found(first: int, replacement: str, how: str) -> Found:
        end = starts[first + size - 1] + len(lines[first + size - 1])
        # Taking out whole lines takes their line break with them.
        if not replacement and end < len(content):
            end += 1
        return Found(starts[first], end, replacement, how)

    trailing = _places(lines, wanted, lambda a, b: a.rstrip() == b.rstrip())
    if len(trailing) == 1:
        return found(trailing[0], new_text, "ignoring trailing spaces")
    if len(trailing) > 1:
        return Missed(
            f"Ignoring trailing spaces it fits {len(trailing)} places, at lines "
            f"{_line_list(trailing)}. Add lines around it to tell them apart."
        )

    indented = _places(lines, wanted, lambda a, b: a.strip() == b.strip())
    if len(indented) > 1:
        return Missed(
            f"Ignoring indentation it fits {len(indented)} places, at lines "
            f"{_line_list(indented)}. Add lines around it to tell them apart."
        )
    if len(indented) == 1:
        first = indented[0]
        moved = _reindented(lines[first : first + size], wanted, new_text.split("\n"))
        if moved is not None:
            return found(first, "\n".join(moved), "ignoring indentation")
        return Missed(
            "The same lines are there with different indentation from line to line:\n"
            f"{_numbered(lines, first, size)}\nCopy the text exactly as it is above."
        )

    if len(lines) > _MAX_FILE_LINES or size > _MAX_OLD_LINES:
        return Missed("Read that part of the file again and copy the text exactly.")
    scored = _scored(lines, wanted)
    if not scored:
        return Missed(
            "Nothing like it is in the file. Read the file again before editing it."
        )
    best, first = scored[0]
    runner_up = _elsewhere(scored, first, size)
    if (
        best >= FUZZY_MINIMUM
        and best - runner_up >= FUZZY_LEAD
        and len(wanted_text.strip()) >= FUZZY_MIN_CHARS
    ):
        return found(
            first,
            _closest_fit(lines[first], wanted[0], new_text),
            f"to the closest text ({best:.0%} the same)",
        )
    return Missed(
        f"The closest text is at line {first + 1}:\n{_numbered(lines, first, size)}\n"
        "Copy the text exactly as it is above."
    )


def _closest_fit(have: str, want: str, new_text: str) -> str:
    """``new_text`` moved by however far the first line was off."""

    file_indent, old_indent = _indent(have), _indent(want)
    if file_indent == old_indent:
        return new_text
    moved: list[str] = []
    for line in new_text.split("\n"):
        if not line.strip():
            moved.append(line)
        elif line.startswith(old_indent):
            moved.append(file_indent + line[len(old_indent) :])
        else:
            moved.append(file_indent + line.lstrip())
    return "\n".join(moved)


def region_after(content: str, start: int, length: int, *, context: int = 2) -> str:
    """The changed lines as they now read, so the model need not read them again."""

    lines = content.split("\n")
    first = content.count("\n", 0, start)
    last = content.count("\n", 0, start + max(length - 1, 0))
    from_line = max(0, first - context)
    to_line = min(len(lines) - 1, last + context)
    shown = lines[from_line : to_line + 1]
    if len(shown) > 30:
        return (
            "\n".join(
                f"{from_line + i + 1}\t{line}" for i, line in enumerate(shown[:30])
            )
            + f"\n(and {len(shown) - 30} more lines)"
        )
    return "\n".join(f"{from_line + i + 1}\t{line}" for i, line in enumerate(shown))


__all__ = [
    "Found",
    "Missed",
    "lines_of",
    "locate",
    "region_after",
    "several_places",
]
