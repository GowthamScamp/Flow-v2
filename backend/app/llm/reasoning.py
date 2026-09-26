"""Separating inline chain-of-thought from the visible answer.

Providers expose reasoning three different ways. OpenAI-compatible services put
it in a dedicated ``delta.reasoning_content`` field, Ollama puts it in
``message.thinking``, and a raw endpoint -- vLLM serving DeepSeek-R1 or Qwen,
most commonly -- emits it inline as ``<think>...</think>`` at the head of the
content stream, because nothing in the OpenAI schema carries it.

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

from typing import Literal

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


__all__ = ["ReasoningSplitter", "Segment"]
