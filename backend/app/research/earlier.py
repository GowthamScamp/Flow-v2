"""What a research question leans on: the chat above it.

Research can be turned on in the middle of a task, so "research this further" may
follow any turn: an answer, steps in an app or the browser, a file. Every stage reads
one question and no conversation. The question is therefore made to stand alone first
(engine.py, S0), and this is what it is made from.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

from ..agent.content import DocumentPart, ImagePart, MessageContent
from ..agent.events import ChatMessage
from ..attachments import REFERENCE_PREFIX, display_text, references_in
from .router import keywords

#: How much of the chat is read to understand a question. A local model reads about
#: 80 tokens a second on a CPU (ADR-036), so it is shown less.
EARLIER_CHARS = 6_000
EARLIER_LOCAL_CHARS = 2_000
#: A longer question says what it is about itself.
LEANING_CHARS = 600

#: Words that point at something said before.
_POINTS_BACK = re.compile(
    r"\b(this|that|these|those|it|its|they|them|their|he|him|his|she|her|ones?"
    r"|above|earlier|previous|previously|same|former|latter|further|more|deeper"
    r"|again|also|else|others?|instead|continue|expand|elaborate)\b"
    r"|^\s*(and|but|or|so|why|what about|how about)\b",
    re.IGNORECASE,
)
#: The user's own file: "the document", "the attached contract", "I uploaded". Not
#: "the PDF format", "the Paris documents" or "the latest papers", which are out there.
_NAMES_A_FILE = re.compile(
    r"\b(this|that|these|those|the|my)\s+(attached|uploaded)\b"
    r"|\bI\s+(have\s+|just\s+)?(attached|uploaded)\b"
    r"|\battached\s+(files?|documents?|pdfs?|spreadsheets?|papers?|reports?)\b"
    r"|\b(this|that|the|my)\s+(file|document|pdf|attachment|spreadsheet)\b"
    r"(?!\s+(files?|formats?|sizes?|types?|standards?|systems?|editors?|readers?)\b)",
    re.IGNORECASE,
)

#: What is asked for, which a question written out may well say in other words.
_ASKS_FOR = re.compile(
    r"research|investigate|explore|study|look|dig|find|check|verify|compare|explain"
    r"|describe|tell|show|give|summari[sz]e|write|make|search|web|online|internet"
    r"|sources?|detail(s|ed)?|deep(ly)?|info(rmation)?|please|want|need|know|learn"
    r"|attached|uploaded",
    re.IGNORECASE,
)
#: A name, a number or an address, which says by itself what is meant.
_NAME = re.compile(r"(?<!^)\b[A-Z][\w-]+|\b\w+\.\w+|\d")


@dataclass(frozen=True)
class Earlier:
    """The chat above a question, as far as understanding the question needs it."""

    #: Who said what, oldest first.
    text: str
    #: The last thing the user asked that says what it is about.
    asked: str


def _file_names(content: MessageContent) -> list[str]:
    names: list[str] = []
    for part in content if isinstance(content, list) else []:
        if isinstance(part, ImagePart):
            names.append("a picture")
        elif isinstance(part, DocumentPart):
            names.append(part.filename)
        elif part.text.startswith(REFERENCE_PREFIX):
            names.append(part.text.partition("\n")[2] or "a file")
    return names


def said(history: Iterable[ChatMessage]) -> list[ChatMessage]:
    """The chat in words: what was asked and what was answered.

    Steps, their results and pictures are left out. A stage has no tools, and a
    provider refuses a call without its result. Files are named, not sent.
    """

    words: list[ChatMessage] = []
    for message in history:
        if message.role not in ("user", "assistant") or message.tool_calls:
            continue
        text = (display_text(message.content) or "").strip()
        names = _file_names(message.content)
        if names:
            text = f"{text}\n[Attached: {', '.join(names)}]".strip()
        if text:
            words.append(replace(message, content=text))
    return words


def _latin(text: str) -> bool:
    return all(
        unicodedata.name(letter, "").startswith("LATIN")
        for letter in text
        if letter.isalpha() and not letter.isascii()
    )


def _seems_to_lean(question: str) -> bool:
    return _POINTS_BACK.search(question) is not None or len(keywords(question)) < 4


def points_back(question: str) -> bool:
    """Whether a question may lean on what was said before it.

    Asking a model for nothing costs a local one a few seconds; researching "this"
    costs the whole run. So a script these words are not known in counts as yes.
    """

    return not _latin(question) or _seems_to_lean(question)


def _names_its_subject(question: str) -> bool:
    return _POINTS_BACK.search(question) is None and len(keywords(question)) >= 2


def with_subject(question: str, above: Earlier) -> str:
    """The question with the one before it, which names its subject: for when no
    model has written it out in time. One with a name of its own needs none."""

    named = _names_its_subject(question) and _NAME.search(question) is not None
    if not above.asked or named or not _seems_to_lean(question):
        return question
    return f"{above.asked} {question}"


def _pieces(text: str) -> set[str]:
    """What a text is about, so that two forms of one word are the same piece."""

    pieces: set[str] = set()
    for word in keywords(text, 10_000):
        if _ASKS_FOR.fullmatch(word) or _POINTS_BACK.fullmatch(word):
            continue
        # Many scripts put no space between words.
        pieces |= (
            {word.lower()[:5]}
            if _latin(word)
            else {word[at : at + 2] for at in range(max(1, len(word) - 1))}
        )
    return pieces


def is_still_asked(written: str, question: str, above: Earlier) -> bool:
    """Whether a question that a model wrote out is still the one the user asked.

    A small model may answer it, or write about something else, and the whole run
    would be about that. It must keep the user's own words, and a good part of the
    others must come from the chat.
    """

    pieces, own = _pieces(written), _pieces(question)
    if _latin(question) and 2 * len(own & pieces) < len(own):
        return False
    known = own | _pieces(f"{above.text} {above.asked}")
    return bool(pieces) and 3 * len(pieces & known) >= len(pieces)


def earlier(history: Iterable[ChatMessage], limit: int) -> Earlier | None:
    """The newest of the chat that fits in ``limit`` characters; None if there is none.

    An answer may be the length of a report: the last one gets up to half the room,
    and older ones only their beginnings.
    """

    history = list(history)
    messages = said(history)
    if not messages:
        return None
    lines: list[str] = []
    left = limit
    answers = 0
    for message in reversed(messages):
        most = limit // 10
        if message.role == "assistant":
            most = limit // 2 if not answers else most
            answers += 1
        text = " ".join(str(message.content).split())
        text = text if len(text) <= most else text[:most].rstrip() + "…"
        line = f"{'User' if message.role == 'user' else 'Assistant'}: {text}"
        if len(line) > left:
            break
        lines.append(line)
        left -= len(line)
    # In the user's words alone: this can become a search, and the name of a file
    # that was attached is nothing to send to a search service.
    questions = [
        text
        for item in history
        if item.role == "user" and (text := (display_text(item.content) or "").strip())
    ]
    asked = next(
        (item for item in reversed(questions) if _names_its_subject(item)),
        questions[0] if questions else "",
    )
    return Earlier("\n".join(reversed(lines)), " ".join(asked.split())[:200])


def _documents(content: MessageContent) -> dict[str, str]:
    """The files of a message that can be read as text: their ids and names."""

    return {
        found[0]: name
        for part in (content if isinstance(content, list) else [])
        if not isinstance(part, ImagePart) and (found := references_in([part]))
        for name in _file_names([part])
    }


def files_meant(question: str, history: Sequence[ChatMessage]) -> list[str]:
    """The files of an earlier message that the question speaks of: by their names,
    or as "the document", which is the last one."""

    sent = [
        files
        for message in reversed(history)
        if message.role == "user" and (files := _documents(message.content))
    ]
    asked = question.casefold()
    named = [
        file
        for files in sent
        for file, name in files.items()
        if name.casefold() in asked
    ]
    if named:
        return named
    return list(sent[0]) if sent and _NAMES_A_FILE.search(question) else []


__all__ = [
    "EARLIER_CHARS",
    "EARLIER_LOCAL_CHARS",
    "LEANING_CHARS",
    "Earlier",
    "earlier",
    "files_meant",
    "is_still_asked",
    "points_back",
    "said",
    "with_subject",
]
