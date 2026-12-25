"""Separating inline chain-of-thought from the visible answer.

Providers expose reasoning three different ways. OpenRouter puts it in a
dedicated ``delta.reasoning`` field, Ollama puts it in ``message.thinking``, and
a model served raw -- one pulled before Ollama had a thinking field, or run
without ``think`` -- emits it inline as ``<think>...</think>`` at the head of
the content stream.

Only the third case needs parsing, and parsing model output is a heuristic, so
the rule here is deliberately narrow: an opening tag counts **only before any
visible content has been produced**. Reasoning models emit the block first and
nothing else does, while a ``<think>`` appearing later in an answer is
overwhelmingly likely to be what a user asked the model to write -- inside a
code fence, an XML example, a discussion of this very feature. Splitting on that
would silently delete part of the answer, which is a far worse failure than
showing a literal tag.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from ..agent.events import ChatMessage

Segment = tuple[Literal["reasoning", "content"], str]

_OPEN = "<think>"
_CLOSE = "</think>"

# Only a pathological all-whitespace stream keeps the splitter undecided, since
# the first visible character resolves it. This bounds that case.
_MAX_PENDING_CHARS = 4_096


class ReasoningSplitter:
    """Route a content stream into reasoning and visible-answer segments.

    Feed decoded chunks in order; each call returns the segments that are now
    unambiguous. Call ``finish`` once the stream ends to flush what was held
    back for tag detection.
    """

    def __init__(self) -> None:
        self._state: Literal["pending", "reasoning", "content"] = "pending"
        self._buffer = ""
        self._seen_reasoning = False

    @property
    def saw_reasoning(self) -> bool:
        return self._state != "pending" and self._seen_reasoning

    def feed(self, chunk: str) -> list[Segment]:
        if not chunk:
            return []
        if self._state == "content":
            return [("content", chunk)]
        if self._state == "reasoning":
            return self._feed_reasoning(chunk)
        return self._feed_pending(chunk)

    def finish(self) -> list[Segment]:
        held, self._buffer = self._buffer, ""
        if not held:
            return []
        if self._state == "reasoning":
            # An unterminated block: the stream ended mid-thought. What was read
            # is still reasoning, and must not be shown as the answer.
            return [("reasoning", held)]
        # Pending resolves to content: whatever was buffered was never a tag.
        self._state = "content"
        return [("content", held)]

    def _feed_pending(self, chunk: str) -> list[Segment]:
        self._buffer += chunk
        stripped = self._buffer.lstrip()
        if not stripped:
            if len(self._buffer) > _MAX_PENDING_CHARS:
                return self._give_up()
            return []
        if stripped.startswith(_OPEN):
            rest = stripped[len(_OPEN) :]
            self._state = "reasoning"
            self._seen_reasoning = True
            # The leading whitespace before the tag is dropped with it.
            self._buffer = ""
            return self._feed_reasoning(rest)
        if _OPEN.startswith(stripped):
            # Still a possible opening tag split across chunks ("<th" + "ink>").
            return []
        return self._give_up()

    def _give_up(self) -> list[Segment]:
        self._state = "content"
        held, self._buffer = self._buffer, ""
        return [("content", held)] if held else []

    def _feed_reasoning(self, chunk: str) -> list[Segment]:
        self._buffer += chunk
        index = self._buffer.find(_CLOSE)
        if index != -1:
            reasoning = self._buffer[:index]
            rest = self._buffer[index + len(_CLOSE) :]
            self._buffer = ""
            self._state = "content"
            segments: list[Segment] = []
            if reasoning:
                segments.append(("reasoning", reasoning))
            if rest:
                segments.append(("content", rest))
            return segments
        # Hold back enough that a closing tag straddling two chunks is still
        # matched next time, rather than leaking "</thi" into the reasoning.
        hold = len(_CLOSE) - 1
        if len(self._buffer) <= hold:
            return []
        emit, self._buffer = self._buffer[:-hold], self._buffer[-hold:]
        return [("reasoning", emit)] if emit else []


#: Where a ``reasoning_details`` entry keeps its readable text, by type. A
#: ``reasoning.encrypted`` entry has none: its ``data`` is sealed.
_DETAIL_TEXT = {"reasoning.text": "text", "reasoning.summary": "summary"}


def detail_text(detail: dict[str, Any]) -> str:
    """The words in one ``reasoning_details`` entry; "" for a sealed one."""

    value = detail.get(_DETAIL_TEXT.get(str(detail.get("type")), ""))
    return value if isinstance(value, str) else ""


class ReasoningDetails:
    """The ``reasoning_details`` of one reply, put together from its stream.

    OpenRouter sends a thought as many small fragments of one entry, a word or
    two each, and expects the whole entry back in the next tool round. Kept
    apart, a few hundred of them outgrew the reply's limit and the context
    window on their JSON alone. So consecutive fragments of one type and index
    become one entry: their text joined, and the signature, id and format from
    whichever fragment carried them (Anthropic's signature comes last, with no
    text). A sealed entry is never joined, and an entry that came whole is
    returned exactly as it was sent.
    """

    def __init__(self) -> None:
        self._entries: list[dict[str, Any]] = []
        #: The text fragments of each entry, joined once at the end.
        self._parts: list[list[str]] = []
        #: The last entry's signature came with its text or after it, so its
        #: text is complete.
        self._sealed = False
        #: Characters of readable text so far, which the reply's limit counts.
        self.chars = 0

    def add(self, detail: dict[str, Any]) -> str:
        """Take the next fragment; returns the readable text in it."""

        text = detail_text(detail)
        self.chars += len(text)
        if self._continues(detail):
            entry = self._entries[-1]
            for key, value in detail.items():
                if entry.get(key) in (None, "unknown"):
                    entry[key] = value
            self._parts[-1].append(text)
        else:
            self._entries.append(dict(detail))
            self._parts.append([text])
            self._sealed = False
        if detail.get("signature"):
            self._sealed = any(self._parts[-1])
        return text

    def _continues(self, detail: dict[str, Any]) -> bool:
        """Whether this is more of the last entry, not one of its own."""

        if not self._entries or detail.get("type") not in _DETAIL_TEXT:
            return False
        last = self._entries[-1]
        if any(last.get(key) != detail.get(key) for key in ("type", "index")):
            return False
        if self._sealed and detail_text(detail) and not detail.get("signature"):
            # More text is a new thought: joined to the signed one it would make
            # the signature wrong. (One that repeats the signature is no other.)
            return False
        return all(
            not detail.get(key) or last.get(key) in (None, detail[key])
            for key in ("id", "signature")
        )

    def finish(self) -> list[dict[str, Any]]:
        for entry, parts in zip(self._entries, self._parts, strict=True):
            if len(parts) > 1:
                entry[_DETAIL_TEXT[entry["type"]]] = "".join(parts)
        return self._entries


def forget_thinking(
    messages: Sequence[ChatMessage], *, keep_newest: bool = False
) -> bool:
    """Take Claude's thinking off these messages; False when they carry none.

    An adapter attaches it for the tool rounds that follow (agent/events.py),
    and the history holds these same messages, so no later request carries it
    either. Only Claude's: Gemini refuses a call whose signature is missing, and
    of the other formats it is not known that the model can go on without them.
    """

    carrying = [
        message
        for message in messages
        if any(
            str(detail.get("format") or "").startswith("anthropic")
            for detail in message.provider_reasoning_details
        )
    ]
    if keep_newest:
        carrying = carrying[:-1]
    for message in carrying:
        message.provider_reasoning = None
        message.provider_reasoning_details.clear()
    return bool(carrying)


__all__ = [
    "ReasoningDetails",
    "ReasoningSplitter",
    "Segment",
    "detail_text",
    "forget_thinking",
]
