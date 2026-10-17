"""Checking a report's cited claims against the stored excerpts.

A claim is one cited unit of the report: a table row, a list item, or a
sentence of prose that carries ``[n]``. Each is compared with the excerpts of
the notes from the source(s) it cites:

1. a lexical check -- the claim's distinctive words and every number in it
   must appear in the excerpts -- settles the clear cases for free;
2. the rest go to a judge model in one batch, which sees only the claim and
   the excerpts;
3. a claim judged unsupported keeps its text but loses its citation and is
   marked "(unverified)", so the report never presents it as sourced.

The pipeline then records how many claims were checked, supported and
flagged; ``citations_validated`` is true only when that check ran.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Literal

_log = logging.getLogger(__name__)

Verdict = Literal["supported", "partial", "unsupported"]

_CITATION = re.compile(r"\[(\d{1,3})\]")
_CITATION_WITH_SPACE = re.compile(r"\s*\[\d{1,3}\]")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(])")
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
UNVERIFIED_MARK = " *(unverified)*"

#: Below these lexical scores a claim goes to the judge; at or above, it is
#: settled without one.
SUPPORTED_AT = 0.75
#: Without a judge, this much overlap is accepted as support.
FALLBACK_SUPPORTED_AT = 0.45


@dataclass
class Claim:
    id: int
    text: str
    citations: list[int]
    #: Character span of the unit in the report.
    start: int
    end: int
    verdict: Verdict | None = None
    lexical: float = 0.0


@dataclass
class VerificationResult:
    markdown: str
    claims: list[Claim]
    judged_by_model: int = 0
    judge_failed: bool = False
    supported: int = 0
    partial: int = 0
    unsupported: int = 0
    invalid_citations: list[int] = field(default_factory=list)

    @property
    def checked(self) -> int:
        return len(self.claims)

    def as_dict(self) -> dict[str, object]:
        return {
            "checked": self.checked,
            "supported": self.supported,
            "partial": self.partial,
            "unsupported": self.unsupported,
            "judged_by_model": self.judged_by_model,
            "judge_failed": self.judge_failed,
            "invalid_citations": self.invalid_citations,
        }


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
    words = {word.lower() for word in _WORD.findall(claim) if word.lower() not in _STOP}
    if not words:
        return 0.0
    present = sum(1 for word in words if word[:6] in evidence)
    return present / len(words)


JudgeCall = Callable[[list[tuple[int, str, list[str]]]], Awaitable[dict[int, Verdict]]]


async def verify_report(
    markdown: str,
    excerpts_for: Callable[[int], list[str]],
    source_count: int,
    judge: JudgeCall | None,
) -> VerificationResult:
    claims = split_claims(markdown)
    result = VerificationResult(markdown=markdown, claims=claims)
    result.invalid_citations = sorted(
        {n for claim in claims for n in claim.citations if not 1 <= n <= source_count}
    )
    undecided: list[Claim] = []
    for claim in claims:
        excerpts = [
            excerpt
            for number in claim.citations
            if 1 <= number <= source_count
            for excerpt in excerpts_for(number)
        ]
        if not excerpts:
            claim.verdict = "unsupported"
            continue
        claim.lexical = lexical_support(claim.text, excerpts)
        if claim.lexical >= SUPPORTED_AT:
            claim.verdict = "supported"
        else:
            undecided.append(claim)
    if undecided and judge is not None:
        batch = [
            (
                claim.id,
                claim.text,
                [
                    excerpt
                    for number in claim.citations
                    if 1 <= number <= source_count
                    for excerpt in excerpts_for(number)
                ][:6],
            )
            for claim in undecided[:60]
        ]
        try:
            verdicts = await judge(batch)
        except Exception:
            # The judge is an improvement over the lexical check, not a
            # requirement; fall back and say so in the result.
            _log.warning("Claim judge failed; using the lexical check", exc_info=True)
            verdicts = {}
            result.judge_failed = True
        for claim in undecided:
            if claim.id in verdicts:
                claim.verdict = verdicts[claim.id]
                result.judged_by_model += 1
    for claim in claims:
        if claim.verdict is None:
            claim.verdict = (
                "supported" if claim.lexical >= FALLBACK_SUPPORTED_AT else "unsupported"
            )
    result.supported = sum(claim.verdict == "supported" for claim in claims)
    result.partial = sum(claim.verdict == "partial" for claim in claims)
    result.unsupported = sum(claim.verdict == "unsupported" for claim in claims)
    result.markdown = apply_verdicts(markdown, claims, source_count)
    return result


def apply_verdicts(markdown: str, claims: list[Claim], source_count: int) -> str:
    """Strip citations from unsupported claims and mark them (unverified)."""

    out = markdown
    for claim in sorted(claims, key=lambda item: item.start, reverse=True):
        unit = out[claim.start : claim.end]
        if claim.verdict == "unsupported":
            stripped = _CITATION_WITH_SPACE.sub("", unit).rstrip()
            if stripped.endswith("|"):
                # Keep the table shape: mark inside the last cell.
                stripped = stripped[:-1].rstrip() + UNVERIFIED_MARK + " |"
            elif stripped and stripped[-1] in ".!?;:":
                stripped = stripped[:-1].rstrip() + UNVERIFIED_MARK + stripped[-1]
            else:
                stripped += UNVERIFIED_MARK
            out = out[: claim.start] + stripped + out[claim.end :]
        elif any(not 1 <= n <= source_count for n in claim.citations):
            cleaned = _CITATION.sub(
                lambda match: (
                    match.group(0) if 1 <= int(match.group(1)) <= source_count else ""
                ),
                unit,
            )
            out = out[: claim.start] + cleaned + out[claim.end :]
    return out


def citation_pairs(markdown: str) -> list[tuple[int, str]]:
    """``(number, claim)`` for every citation occurrence, in order."""

    pairs = []
    for claim in split_claims(markdown):
        for number in claim.citations:
            pairs.append((number, claim.text[:2_000]))
    return pairs
