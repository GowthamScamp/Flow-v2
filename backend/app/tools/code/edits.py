"""Several replacements in one edit, each matched against the file as it was.

After Pi's edit tool (earendil-works/pi v1.5.2): every edit is found in the
original text, not in the text the earlier edits left; each must be found once;
no two may overlap; and they are written as one change, so the file is never
left half edited. Flow's matching ladder (match.locate) finds an edit that is
not exactly what the file says, unless exact edits are asked for. Line endings
and a byte order mark are kept by the write itself (diff.atomic_write_text).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise

from .match import Found, locate, several_places


@dataclass(frozen=True)
class Applied:
    """The file after every edit, and where each one's new text now is."""

    content: str
    #: (start, length) of each replacement in ``content``, in file order.
    regions: list[tuple[int, int]]
    #: How each was matched when it was not exact, for the summary.
    fuzzy: int


def apply_edits(content: str, edits: Sequence[object], *, exact: bool) -> Applied | str:
    """Apply ``edits`` to ``content``; a message for the model when one cannot."""

    if not edits:
        return "edits is empty: give at least one old_string and new_string."
    spans: list[tuple[int, int, str, int]] = []
    fuzzy = 0
    for number, edit in enumerate(edits, start=1):
        if not isinstance(edit, dict):
            return f"edit {number} must be an object with old_string and new_string."
        old, new = edit.get("old_string"), edit.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str):
            return f"edit {number} needs old_string and new_string, both text."
        if not old:
            return f"edit {number}: old_string must not be empty."
        if old == new:
            return f"edit {number}: old_string and new_string are identical."
        count = content.count(old)
        if count > 1:
            return (
                f"edit {number}: old_string is not unique. "
                f"{several_places(content, old)} Add lines around it to tell them "
                "apart."
            )
        if count == 1:
            start = content.index(old)
            spans.append((start, start + len(old), new, number))
            continue
        if exact:
            return (
                f"edit {number}: old_string not found. Each edit must match the "
                "file as it was before any of them, exactly."
            )
        outcome = locate(content, old, new)
        if not isinstance(outcome, Found):
            return (
                f"edit {number}: old_string not found. Each edit is matched against "
                f"the file as it was before any of them. {outcome.hint}"
            )
        fuzzy += 1
        spans.append((outcome.start, outcome.end, outcome.replacement, number))

    spans.sort()
    for (_, end, _, first), (start, _, _, second) in pairwise(spans):
        if start < end:
            return (
                f"edits {first} and {second} overlap. Merge them into one edit, or "
                "make each old_string cover only its own lines."
            )
    pieces: list[str] = []
    regions: list[tuple[int, int]] = []
    at = 0
    written = 0
    for start, end, replacement, _ in spans:
        pieces.append(content[at:start])
        written += start - at
        regions.append((written, len(replacement)))
        pieces.append(replacement)
        written += len(replacement)
        at = end
    pieces.append(content[at:])
    updated = "".join(pieces)
    if updated == content:
        return "the edits change nothing."
    return Applied(updated, regions, fuzzy)
