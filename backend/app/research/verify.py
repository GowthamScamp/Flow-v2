"""A report's cited claims, and a lexical check of one against its excerpts.

A claim is one cited unit of the report: a table row, a list item, or a
sentence of prose that carries ``[n]``. ``lexical_support`` scores how much of
a claim's substance -- its distinctive words, and every number in it -- appears
in the excerpts it cites. The research engine judges risky sentences itself
(``engine._entail``); these helpers serve the citation index and the research
eval's scoring.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from .text import OTHER_SENTENCE_ENDS, words

if TYPE_CHECKING:
    from ..tools.research.notes import Note

Verdict = Literal["supported", "partial", "unsupported"]

_CITATION = re.compile(r"\[(\d{1,3})\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])|" + OTHER_SENTENCE_ENDS)
#: Where the engine's list of sources starts: what follows cites nothing.
_SOURCE_LIST = re.compile(r"^##\s+Sources\s*$", re.MULTILINE)
_WORD = re.compile(r"[A-Za-z][A-Za-z\-]{3,}")
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*%?")
_STOP = frozenset(
    (
        "about",
        "above",
        "after",
        "again",
        "against",
        "also",
        "among",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "could",
        "does",
        "doing",
        "during",
        "each",
        "from",
        "further",
        "have",
        "having",
        "here",
        "into",
        "itself",
        "more",
        "most",
        "other",
        "over",
        "same",
        "should",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "under",
        "until",
        "very",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
        "shows",
        "show",
        "according",
        "report",
        "reports",
        "found",
        "finds",
        "study",
        "states",
        "stated",
        "said",
        "says",
        "source",
        "sources",
    )
)


@dataclass
class Claim:
    id: int
    text: str
    citations: list[int]
    #: Character span of the unit in the report.
    start: int
    end: int


def _units(markdown: str) -> list[tuple[int, int]]:
    """Spans of table rows, list items and prose sentences."""

    spans: list[tuple[int, int]] = []
    offset = 0
    for line in markdown.splitlines(keepends=True):
        stripped = line.strip()
        start, end = offset, offset + len(line.rstrip("\r\n"))
        offset += len(line)
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("|") or re.match(r"^([-*+]|\d+\.)\s", stripped):
            spans.append((start, end))
            continue
        cursor = start
        for piece in _SENTENCE.split(line.rstrip("\r\n")):
            index = markdown.find(piece, cursor, end + 1)
            if index < 0:
                continue
            spans.append((index, index + len(piece)))
            cursor = index + len(piece)
    return spans


def split_claims(markdown: str) -> list[Claim]:
    claims: list[Claim] = []
    for start, end in _units(markdown):
        text = markdown[start:end]
        numbers = [int(value) for value in _CITATION.findall(text)]
        if not numbers:
            continue
        claims.append(
            Claim(
                id=len(claims) + 1,
                text=_CITATION.sub("", text).strip(" |-*+"),
                citations=sorted(set(numbers)),
                start=start,
                end=end,
            )
        )
    return claims


def _normalise(text: str) -> str:
    return " ".join(text.lower().replace(",", "").split())


def lexical_support(claim: str, excerpts: list[str]) -> float:
    """0..1: how much of the claim's substance appears in the excerpts.

    Every number in the claim must appear in the excerpts, or the score is 0:
    a claim that changes a figure is not supported however many words match.
    """

    evidence = _normalise(" ".join(excerpts))
    if not evidence:
        return 0.0
    for number in _NUMBER.findall(claim.replace(",", "")):
        if number.rstrip("%") not in evidence:
            return 0.0
    if claim.isascii():
        wanted = {
            word.lower() for word in _WORD.findall(claim) if word.lower() not in _STOP
        }
        present = sum(1 for word in wanted if word[:6] in evidence)
    else:
        # A curly apostrophe or a dash brings an English claim here too, so its
        # words still match by how they begin ("improved", "improving").
        wanted = {word for word in words(claim) if word not in _STOP}
        found = words(evidence)
        known, text = set(found), " ".join(found)
        present = sum(
            1
            for word in wanted
            if word in known or (word.isascii() and len(word) > 3 and word[:6] in text)
        )
    return present / len(wanted) if wanted else 0.0


def supporting_note(claim: str, notes: Sequence[Note]) -> Note | None:
    """The note a cited sentence rests on: the one whose text supports it most.

    The first when none stands out, so a citation always opens something its
    source really says.
    """

    return max(
        notes,
        key=lambda note: lexical_support(claim, [note.text, note.excerpt or ""]),
        default=None,
    )


def citation_pairs(markdown: str) -> list[tuple[int, str]]:
    """``(number, claim)`` for every citation occurrence, in order. The list
    of sources at the end is not a claim about each source."""

    headings = list(_SOURCE_LIST.finditer(markdown))
    if headings:
        markdown = markdown[: headings[-1].start()]
    pairs = []
    for claim in split_claims(markdown):
        for number in claim.citations:
            pairs.append((number, claim.text[:2_000]))
    return pairs
