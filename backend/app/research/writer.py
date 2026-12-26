"""S4/D8 writing and S5/D9 checking: answers tagged [E#], citations by source.

The writer sees the evidence ledger only and tags each claim with the entries
it rests on. The text streams to the user with each tag already turned into
the source's citation number ([E3] -> [2]), so what is read live is what is
kept. Checking is deterministic: every tag must exist, a sentence's numbers
must appear in the evidence it cites, and a time-sensitive claim needs a date.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal

from . import prompts
from .evidence import Evidence, numbers_in
from .gate import TIER_LABEL
from .text import OTHER_SENTENCE_ENDS

OutputFormat = Literal["chat", "detailed", "comparison", "literature", "fact_check"]
OUTPUT_FORMATS: tuple[OutputFormat, ...] = (
    "chat",
    "detailed",
    "comparison",
    "literature",
    "fact_check",
)
#: Formats that make a report in the report panel; "chat" answers in the chat.
REPORT_FORMATS = frozenset({"detailed", "comparison", "literature", "fact_check"})

_SHAPE: dict[str, str] = {
    "chat": (
        "Answer in about {words} words of clear Markdown: the direct answer "
        "first, then the facts that support it, in short paragraphs or a few "
        "bullets. Use a small table only when it makes a comparison clearer."
    ),
    "detailed": (
        "Write a report of about {words} words in Markdown: '## Summary' "
        "(three to five sentences), '## Findings' with one '###' heading per "
        "theme, a '## Evidence at a glance' table (claim | evidence | sources), "
        "and '## Conflicts and single-source claims'."
    ),
    "comparison": (
        "Write a comparison of about {words} words in Markdown: one sentence on "
        "what is compared, a table with one row per criterion and one column per "
        "option (cite inside cells), then '## Verdict' saying which fits which "
        "need."
    ),
    "literature": (
        "Write a literature review of about {words} words in Markdown: the main "
        "lines of research, their methods and key findings, where they disagree, "
        "and what remains open."
    ),
    "fact_check": (
        "Write a fact-check of about {words} words in Markdown: start with "
        "'**Verdict:**' (True, Mostly true, Mixed, Mostly false, False or "
        "Unverifiable), then '## Evidence for', '## Evidence against', and "
        "'## Context'."
    ),
}

WRITE_SYSTEM = (
    "You write a research answer from an evidence ledger and nothing else.\n"
    "- Tag every factual sentence with the evidence it rests on, right after "
    "the claim: [E3] or [E3][E7]. Use only tags listed in the ledger.\n"
    "- State nothing the ledger does not support. Where the evidence does not "
    "cover part of the question, say so plainly instead of guessing.\n"
    "- Where sources disagree, say so and cite both sides.\n"
    "- Mark a claim that rests on one source only with '(single source)'.\n"
    "- For anything that changes over time, say 'as of <date>' using the "
    "evidence's date.\n"
    "- Write in the language of the question. Do not add a list of sources: "
    "it is added for you.\n" + prompts.UNTRUSTED_RULE
)

#: The tagging rule again, after a long ledger, for a small model.
TAG_REMINDER = (
    "Remember: tag every factual sentence with the evidence it rests on, "
    "like [E3], using only the tags above."
)

SUMMARY_SYSTEM = (
    "You write the chat summary of a finished research report from its "
    "evidence ledger: four to six sentences that answer the question, the "
    "main conflicts, and what rests on a single source. Tag each claim with "
    "its evidence, like [E3]. Use only tags listed in the ledger.\n"
    + prompts.UNTRUSTED_RULE
)

OUTLINE_SYSTEM = (
    "You outline a research report. Reply with ONE JSON object only:\n"
    '{"sections":[{"heading":"…","evidence":["E1","E4"]}]}\n'
    "Three to five sections; each lists the evidence tags it will use. Use "
    "only tags from the ledger." + prompts.UNTRUSTED_RULE
)


_FACT_CHECK = re.compile(
    r"\b(is it true|true that|is that true|fact[- ]?check|debunk|hoax|myth|"
    r"really (true|work|happen)|claim that|did .+ really)\b",
    re.IGNORECASE,
)


def report_shape(output: str, question: str, intent: str) -> str:
    """A report takes the shape its question asks for (the owner's review,
    2026-11-08: two formats in the menu, not five). "chat" stays "chat"; an
    older client's explicit shape is kept."""

    if output != "detailed":
        return output
    if intent == "comparison":
        return "comparison"
    if _FACT_CHECK.search(question):
        return "fact_check"
    if intent == "scholarly":
        return "literature"
    return "detailed"


def shape(output: str, words: int) -> str:
    return _SHAPE.get(output, _SHAPE["chat"]).replace("{words}", str(words))


def ledger_text(ledger: list[Evidence], numbers: dict[int, int]) -> str:
    """The ledger as the writer reads it: tag, source, tier, date, quote."""

    lines: list[str] = []
    for item in ledger:
        about = " · ".join(
            part
            for part in (
                f"source {numbers.get(item.id, item.source_index)}",
                item.url.split("/")[2] if "//" in item.url else item.url,
                TIER_LABEL.get(item.tier, item.tier),
                f"dated {item.date}" if item.date else "",
            )
            if part
        )
        lines.append(f'[{item.tag}] ({about})\n  "{item.quote}"')
    return "\n".join(lines)


#: How an answer lists a page it read (Engine._sources_section).
_LISTED_PAGE = re.compile(r"^\[\d+\] .* — .*<https?://[^\s<>]+>$", re.MULTILINE)


def lists_pages(answer: str) -> bool:
    """Whether an answer lists web pages as its sources, as research does."""

    _, found, sources = answer.rpartition("## Sources\n")
    return bool(found) and _LISTED_PAGE.search(sources) is not None


def source_numbers(ledger: list[Evidence]) -> tuple[dict[int, int], list[str]]:
    """Each entry's citation number, and the cited URLs in number order: one
    number per source, in the order the ledger first reaches it."""

    order: list[str] = []
    numbers: dict[int, int] = {}
    for item in ledger:
        if item.url not in order:
            order.append(item.url)
        numbers[item.id] = order.index(item.url) + 1
    return numbers, order


_TAG_GROUP = re.compile(r"\[(\s*E\d+(?:\s*[,;]?\s*E?\d+)*\s*)\]")
#: A tag group with the spaces before it, which go when the whole group does.
_SPACED_GROUP = re.compile(r"([ \t]*)" + _TAG_GROUP.pattern)
_TAG = re.compile(r"E?(\d+)")
_ADJACENT_SAME = re.compile(r"\[(\d+)\](?:\s*\[\1\])+")
_LAST_CITATION = re.compile(r"\[(\d+)\]$")


def cite(text: str, numbers: dict[int, int]) -> str:
    """[E3] -> [2], [E3, E7] -> [2][5]; a tag not in the ledger is dropped,
    with the space before it ("a hole [E9]." -> "a hole.")."""

    def replace(match: re.Match[str]) -> str:
        cited: list[int] = []
        for tag in _TAG.finditer(match.group(2)):
            number = numbers.get(int(tag.group(1)))
            if number is not None and number not in cited:
                cited.append(number)
        if not cited:
            return ""
        return match.group(1) + "".join(f"[{number}]" for number in cited)

    converted = _SPACED_GROUP.sub(replace, text)
    return _ADJACENT_SAME.sub(lambda match: f"[{match.group(1)}]", converted)


class CitationStream:
    """``cite`` over streamed text: a tag split between two chunks is held
    back until it closes, so the reader never sees a half tag. Trailing
    spaces wait too, in case a tag that is dropped follows them."""

    def __init__(self, numbers: dict[int, int]) -> None:
        self._numbers = numbers
        self._held = ""
        #: The citation the text shown so far ends with, if it ends with one.
        self._last: str | None = None

    def feed(self, delta: str) -> str:
        text = self._held + delta
        cut = text.rfind("[")
        if cut != -1 and "]" not in text[cut:] and len(text) - cut < 48:
            self._held, ready = text[cut:], text[:cut]
        else:
            self._held, ready = "", text
        kept = ready.rstrip(" \t")
        self._held = ready[len(kept) :] + self._held
        return self._shown(cite(kept, self._numbers))

    def flush(self) -> str:
        held, self._held = self._held, ""
        return self._shown(cite(held, self._numbers))

    def _shown(self, text: str) -> str:
        """``text`` without a citation that repeats the one just shown: two
        tags of one source can arrive in different chunks ("[4]" + "[4]")."""

        if self._last is not None:
            text = re.sub(rf"^(?:\s*\[{self._last}\])+", "", text)
        if text:
            end = _LAST_CITATION.search(text)
            self._last = end.group(1) if end else None
        return text


# -- checking (S5 / D9) ---------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9*\[(])|\n+|" + OTHER_SENTENCE_ENDS)
#: Tags written after a sentence's full stop, with what may close it and a short
#: note in between: the writer is asked for "(single source)", in any language.
_TAGS_AFTER_STOP = re.compile(
    r"([.!?])([\"'\u201d\u2019)*_]*(?:[ \t]*[*_]*\([^().!?\[\]\n]{1,40}\)[*_]*)?)"
    r"[ \t]*((?:" + _TAG_GROUP.pattern + r"[ \t]*)+)"
)
#: A line that puts its tags before what they are for: "- [E1] The tower ...".
_TAGS_FIRST = re.compile(r"[ \t>*+#-]*(?:\d+[.)][ \t]+)?" + _TAG_GROUP.pattern)
_TIME_SENSITIVE = re.compile(
    r"\b(currently|now|latest|today|recent(ly)?|this year|as of|so far|to date|"
    r"price|costs?|ranked?|record|population)\b",
    re.IGNORECASE,
)
_DATE_WORDS = re.compile(r"\b(19|20)\d{2}\b|\bas of\b", re.IGNORECASE)
_RISKY = re.compile(
    r"\b(more|less|fewer|greater|higher|lower|better|worse|faster|slower|than|"
    r"because|due to|caus(e|es|ed)|leads? to|results? in|increase[sd]?|"
    r"decrease[sd]?)\b|\d",
    re.IGNORECASE,
)


@dataclass
class Check:
    """What the deterministic check found in a draft."""

    sentences: int = 0
    cited: int = 0
    invalid_tags: list[str] = field(default_factory=list)
    #: Sentences whose numbers appear in none of the evidence they cite.
    unmatched_numbers: list[str] = field(default_factory=list)
    #: Time-sensitive sentences that give no date.
    undated: list[str] = field(default_factory=list)
    #: Comparative, causal or numeric sentences, with the tags they cite.
    risky: list[tuple[str, list[int]]] = field(default_factory=list)

    @property
    def matched(self) -> int:
        return self.cited - len(self.unmatched_numbers)

    def as_dict(self) -> dict[str, object]:
        return {
            "sentences": self.sentences,
            "cited": self.cited,
            "matched": self.matched,
            "invalid_tags": self.invalid_tags[:20],
            "unmatched_numbers": len(self.unmatched_numbers),
            "undated": len(self.undated),
        }


def _plain(sentence: str) -> str:
    return _TAG_GROUP.sub("", sentence).strip()


def _tags_inside(draft: str) -> str:
    """``draft`` with a tag written after a full stop moved in front of it.

    "It is 330 metres tall. [E1]" is a common way to cite, and split at the
    full stop the sentence had no source and the next one had a wrong one.
    """

    def move(match: re.Match[str]) -> str:
        after = match.string[match.end() :].lstrip(" \t")
        cited = match.string[: match.start()].endswith("]")
        if after[:1].islower() or (cited and after.strip()):
            # "[E3] reports a fall": the tag is the next sentence's subject. Or
            # this sentence has its source already, and the tag is not for it.
            return match.group(0)
        space = " " if after[:1] not in {"", "\r", "\n"} else ""
        stop, closers, tags = match.group(1), match.group(2), match.group(3)
        return f"{closers} {tags.strip()}{stop}{space}"

    return "".join(
        line if _TAGS_FIRST.match(line) else _TAGS_AFTER_STOP.sub(move, line)
        for line in draft.splitlines(keepends=True)
    )


def check(draft: str, ledger: list[Evidence]) -> Check:
    by_id = {item.id: item for item in ledger}
    result = Check()
    for raw in _SENTENCE.split(_tags_inside(draft)):
        sentence = raw.strip()
        if len(sentence) < 15 or sentence.startswith(("#", "|")):
            continue
        result.sentences += 1
        tags = [
            int(tag.group(1))
            for group in _TAG_GROUP.finditer(sentence)
            for tag in _TAG.finditer(group.group(1))
        ]
        if not tags:
            continue
        result.cited += 1
        valid = [tag for tag in tags if tag in by_id]
        result.invalid_tags.extend(f"E{tag}" for tag in tags if tag not in by_id)
        text = _plain(sentence)
        evidence_numbers = {number for tag in valid for number in by_id[tag].numbers}
        evidence_text = " ".join(by_id[tag].quote for tag in valid)
        for number in numbers_in(text):
            bare = number.replace(",", "").rstrip("%").strip()
            if len(bare) < 2 or bare in {"19", "20"}:
                continue
            if number not in evidence_numbers and bare not in evidence_text.replace(
                ",", ""
            ):
                result.unmatched_numbers.append(text)
                break
        if (
            _TIME_SENSITIVE.search(text)
            and not _DATE_WORDS.search(text)
            and not any(by_id[tag].date for tag in valid)
        ):
            result.undated.append(text)
        if _RISKY.search(text):
            result.risky.append((text, valid))
    return result


def mark(draft: str, sentences: list[str], note: str) -> str:
    """``draft`` with ``note`` after each of ``sentences`` (as ``check`` reports
    them, without their tags): after the sentence itself, not after whatever
    else its paragraph goes on to say."""

    wanted = set(sentences)
    if not wanted:
        return draft
    draft = _tags_inside(draft)
    out: list[str] = []
    start = 0
    for end in [*_SENTENCE.finditer(draft), None]:
        piece = draft[start : end.start() if end else len(draft)]
        out.append(piece)
        if _plain(piece.strip()) in wanted:
            out.append(note)
        if end is not None:
            out.append(end.group(0))
            start = end.end()
    return "".join(out)


def check_note(found: Check, unconfirmed: int = 0) -> str:
    """The sentence the answer ends with about how it was checked."""

    if not found.cited:
        return "No sentence in this answer could be tied to a source."
    note = (
        f"Checked automatically: {found.matched} of {found.cited} cited "
        "statements match the evidence they cite"
    )
    if found.unmatched_numbers:
        note += (
            f"; {len(found.unmatched_numbers)} give a number the cited evidence "
            "does not contain"
        )
    if unconfirmed:
        note += f"; {unconfirmed} could not be confirmed against their sources"
    return note + "."


__all__ = [
    "OUTLINE_SYSTEM",
    "OUTPUT_FORMATS",
    "REPORT_FORMATS",
    "SUMMARY_SYSTEM",
    "TAG_REMINDER",
    "WRITE_SYSTEM",
    "Check",
    "CitationStream",
    "OutputFormat",
    "check",
    "check_note",
    "cite",
    "ledger_text",
    "mark",
    "shape",
    "source_numbers",
]
