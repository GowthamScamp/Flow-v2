"""S3/D5: evidence, as a ledger of claims tied to numbered sentences.

Each kept source's text is split into numbered sentences. The model is asked
only which sentences support which claim; the quote is rebuilt from those
sentences, so it is the source's own words by construction and passes the
same check every note does. Before the model answers -- or if it does not in
time -- a deterministic floor picks each source's best sentences.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import prompts
from .gate import Candidate
from .quality import relevance_score
from .text import OTHER_SENTENCE_ENDS, SENTENCE_MARKS, comparable, reading_length

#: Sentences are cut at a full stop, question or exclamation mark followed by
#: space and a capital or digit, at a line break, or at a heading mark inside
#: a line (a page's menu, title and heading joined into one).
_SENTENCE_END = re.compile(
    r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])|\n+|\s+#{1,6}\s+|" + OTHER_SENTENCE_ENDS
)
#: A sentence ends in a full stop, question or exclamation mark, perhaps
#: inside a closing quote or bracket; a title, a menu or a table cell does not.
_PROSE_END = re.compile(
    rf"[{SENTENCE_MARKS}][\"'\u201d\u2019)\]\u00bb\u300d\u300f\uff09]*$"
)
_NUMBER = re.compile(
    r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?(?:\s?%|\s?(?:km|kg|m|s|K|°C|°F))?"
)
_DATE = re.compile(
    r"\b(?:\d{4}-\d{2}-\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)"
    r"[a-z]*\.? \d{1,2},? \d{4}|\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|"
    r"Nov|Dec)[a-z]* \d{4}|(?:19|20)\d{2})\b"
)
_MAX_SENTENCE_CHARS = 600
_MAX_SENTENCES = 60

EVIDENCE_SYSTEM = (
    "You extract evidence for a research question from numbered sentences of "
    "web sources. Reply with ONE JSON object only:\n"
    '{"evidence":[{"source":2,"sentences":[3,4],"claim":"one short claim the '
    'sentences state"}]}\n'
    "Rules: use only sentence numbers shown under that source; a claim must be "
    "stated by its sentences, not inferred; prefer sentences with facts, "
    "numbers and dates; at most 3 items per source; skip sources that do not "
    "bear on the question.\n" + prompts.UNTRUSTED_RULE
)


@dataclass
class Sentences:
    """One source's text as numbered sentences (1-based)."""

    items: list[str]

    def pick(self, ids: list[int]) -> str:
        chosen = [
            self.items[i - 1] for i in sorted(set(ids)) if 1 <= i <= len(self.items)
        ]
        return " ".join(chosen)


#: Markdown a page's extracted text carries: heading, quote and list marks at
#: a line's start, table bars, emphasis and link brackets.
_LEADING_MARKS = re.compile(r"^(?:[#>*+\-|]+\s*|\d+[.)]\s+)+")
_INLINE_MARKS = re.compile(r"\*\*|__|`|\s\|\s|^\||\|$")
_LINK = re.compile(r"!?\[([^\[\]]*)\]\((?:[^()]++|\([^()]*\))*+\)")
#: A gap in a page, however long, is one space or one line break. The patterns
#: here look for what follows a gap: over thousands of spaces (a table in a text
#: file, a page's empty lines) their time grew with the square of the length,
#: with everything else in Flow waiting.
_SPACES = re.compile(r"[^\S\n]+")
_BREAKS = re.compile(r" ?\n[ \n]*")


def _plain_text(piece: str) -> str:
    """One sentence as words: a quote read from a page should not carry its
    Markdown into the answer ("# LiFePO4 vs NMC ...")."""

    text = _LINK.sub(r"\1", " ".join(piece.split()))
    text = _LEADING_MARKS.sub("", text)
    return " ".join(_INLINE_MARKS.sub(" ", text).split())


def _fit(question: str, sentence: str) -> float:
    """How well a sentence answers: fit to the question, numbers first
    among equals, and half as well for a title or a menu, which name the
    question's words without saying anything about them."""

    score = relevance_score(question, sentence) + (
        0.1 if _NUMBER.search(sentence) else 0.0
    )
    return score if _PROSE_END.search(sentence) else score / 2


def _best_in_order(scores: list[float], most: int) -> list[int]:
    """Positions of the ``most`` best scores, in reading order."""

    best = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:most]
    return sorted(best)


def split_sentences(text: str, question: str = "") -> Sentences:
    """At most 60 sentences: the first ones, or for a long text (a whole page
    or the user's file), the ones that best fit the question, in order."""

    text = _BREAKS.sub("\n", _SPACES.sub(" ", text))
    pieces = [_plain_text(part) for part in _SENTENCE_END.split(text)]
    kept = [
        piece[:_MAX_SENTENCE_CHARS] for piece in pieces if reading_length(piece) >= 25
    ]
    if len(kept) > _MAX_SENTENCES and question:
        scores = [_fit(question, piece) for piece in kept]
        kept = [kept[i] for i in _best_in_order(scores, _MAX_SENTENCES)]
    return Sentences(kept[:_MAX_SENTENCES])


@dataclass
class Evidence:
    """One ledger entry: a claim, the sentences that state it, where from."""

    id: int
    source_index: int
    url: str
    title: str
    claim: str
    quote: str
    sentence_ids: list[int] = field(default_factory=list)
    date: str | None = None
    numbers: list[str] = field(default_factory=list)
    tier: str = "T3"
    #: "model" when the model chose the sentences, "floor" when code did.
    by: str = "floor"

    @property
    def tag(self) -> str:
        return f"E{self.id}"


def numbers_in(text: str) -> list[str]:
    return list(
        dict.fromkeys(match.group(0).strip() for match in _NUMBER.finditer(text))
    )[:12]


def date_in(text: str, published: str | None) -> str | None:
    found = _DATE.search(text)
    if found:
        return found.group(0)
    return published[:10] if published else None


def _entry(
    ledger: list[Evidence],
    index: int,
    source: Candidate,
    sentences: Sentences,
    ids: list[int],
    claim: str,
    by: str,
) -> Evidence | None:
    quote = sentences.pick(ids)
    if reading_length(quote) < 20:
        return None
    return Evidence(
        id=len(ledger) + 1,
        source_index=index,
        url=source.url,
        title=source.title or source.host,
        claim=" ".join(claim.split())[:400] or quote[:300],
        quote=quote,
        sentence_ids=sorted(set(ids)),
        date=date_in(quote, source.published),
        numbers=numbers_in(quote),
        tier=source.tier,
        by=by,
    )


def floor_evidence(
    question: str,
    sources: list[Candidate],
    split: dict[int, Sentences],
    *,
    per_source: int = 2,
) -> list[Evidence]:
    """Each source's best sentences, by fit to the question, numbers first
    among equals. Takes a few milliseconds and needs no model. A page in
    another script than the question shares no word with it whatever it says;
    its sentences count then, on the search engine's word that it fits."""

    ledger: list[Evidence] = []
    for index, source in enumerate(sources, start=1):
        sentences = split.get(index)
        if sentences is None or not sentences.items:
            continue
        scored = sorted(
            range(1, len(sentences.items) + 1),
            key=lambda i: _fit(question, sentences.items[i - 1]),
            reverse=True,
        )
        for sentence_id in scored[:per_source]:
            sentence = sentences.items[sentence_id - 1]
            if relevance_score(question, sentence) <= 0.0 and comparable(
                question, sentence
            ):
                continue
            item = _entry(ledger, index, source, sentences, [sentence_id], "", "floor")
            if item is not None:
                item.claim = item.quote[:300]
                ledger.append(item)
    return ledger


def evidence_prompt(
    question: str, sources: list[tuple[int, Candidate]], split: dict[int, Sentences]
) -> str:
    """The numbered sentences of a batch of sources, about 600 tokens each:
    all of a short source; of a longer one, those that best fit the question,
    in order and under their own numbers."""

    blocks: list[str] = []
    for index, source in sources:
        sentences = split.get(index)
        if sentences is None:
            continue
        lines = [
            f"  [{number}] {sentence}"
            for number, sentence in enumerate(sentences.items, start=1)
        ]
        budget = 2_400  # characters: about 600 tokens per source
        if sum(len(line) for line in lines) > budget:
            ranked = sorted(
                range(len(lines)),
                key=lambda i: _fit(question, sentences.items[i]),
                reverse=True,
            )
            chosen: list[int] = []
            for position in ranked:
                if budget - len(lines[position]) < 0:
                    continue
                budget -= len(lines[position])
                chosen.append(position)
            lines = [lines[position] for position in sorted(chosen)]
        about = f"{source.host}" + (
            f", {source.published[:10]}" if source.published else ""
        )
        blocks.append(f"Source {index}: {source.title} ({about})\n" + "\n".join(lines))
    return f"Question: {question}\n\n" + "\n\n".join(blocks)


def parse_evidence(
    reply: str,
    sources: dict[int, Candidate],
    split: dict[int, Sentences],
    ledger: list[Evidence],
) -> list[Evidence]:
    """The model's picks as ledger entries; picks that name no real sentence
    are dropped."""

    data = prompts.parse_json_object(reply)
    raw = data.get("evidence") if data else None
    added: list[Evidence] = []
    per_source: dict[int, int] = {}
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        try:
            index = int(str(item.get("source")))
        except ValueError:
            continue
        source = sources.get(index)
        sentences = split.get(index)
        if source is None or sentences is None or per_source.get(index, 0) >= 3:
            continue
        ids: list[int] = []
        for value in item.get("sentences") or []:
            try:
                ids.append(int(str(value)))
            except ValueError:
                continue
        entry = _entry(
            [*ledger, *added],
            index,
            source,
            sentences,
            [i for i in ids if 1 <= i <= len(sentences.items)],
            str(item.get("claim") or ""),
            "model",
        )
        if entry is not None:
            per_source[index] = per_source.get(index, 0) + 1
            added.append(entry)
    return added


def merge(floor: list[Evidence], model: list[Evidence]) -> list[Evidence]:
    """The model's evidence first; the floor fills in sources it skipped.
    Renumbered from E1."""

    covered = {item.source_index for item in model}
    combined = [*model, *(item for item in floor if item.source_index not in covered)]
    combined.sort(key=lambda item: (item.source_index, item.sentence_ids[:1]))
    for number, item in enumerate(combined, start=1):
        item.id = number
    return combined


def thin(ledger: list[Evidence]) -> bool:
    """Too little to answer from: fewer than three items, or one site only."""

    return (
        len(ledger) < 3
        or len({item.url.split("/")[2] for item in ledger if "//" in item.url}) < 2
    )


__all__ = [
    "EVIDENCE_SYSTEM",
    "Evidence",
    "Sentences",
    "date_in",
    "evidence_prompt",
    "floor_evidence",
    "merge",
    "numbers_in",
    "parse_evidence",
    "split_sentences",
    "thin",
]
