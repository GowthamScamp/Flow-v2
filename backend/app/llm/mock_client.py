"""
A scripted LLM client that needs no API key. It drives the loop through a real
tool round trip so Phase 1 is provable end-to-end offline, and it's the backbone
of the loop's tests.

Two ways to use it:

* **Default script** — call ``echo`` once, then, after seeing the observation,
  stream a short final answer. This is what the harness uses with no key.
* **Custom turns** — pass an explicit list of ``MockTurn`` for tests that need a
  specific sequence (e.g. "call a tool that fails", "never stop", "answer
  immediately"). The client returns each turn in order, holding on the last.

It streams the final answer token-by-token so the streaming path is exercised
too, mirroring how a real provider behaves.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ..agent.content import content_text
from ..agent.events import ChatMessage, ToolCall, Usage
from .base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from .recordings import RecordingLLMClient as RecordingLLMClient
from .recordings import ReplayLLMClient as ReplayLLMClient


@dataclass
class MockTurn:
    """One scripted model response.

    Exactly one of ``text`` / ``tool_calls`` is the point of the turn:
    * ``tool_calls`` set  -> stop_reason "tool_calls" (the loop will run them).
    * ``text`` only       -> stop_reason "end_turn" (a final answer).
    """

    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


def _default_script() -> list[MockTurn]:
    return [
        # Turn 1: ask to echo something.
        MockTurn(
            tool_calls=[
                ToolCall(
                    id="call_1",
                    name="echo",
                    arguments='{"text": "hello from the loop"}',
                )
            ]
        ),
        # Turn 2: after seeing the echoed observation, answer.
        MockTurn(text="Done — the echo tool returned: hello from the loop"),
    ]


class MockLLMClient:
    """A deterministic, offline LLMClient. Satisfies the ``LLMClient`` protocol."""

    def __init__(self, turns: list[MockTurn] | None = None) -> None:
        self._turns = turns if turns is not None else _default_script()
        self._index = 0

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        turn = self._turns[min(self._index, len(self._turns) - 1)]
        self._index += 1

        if turn.tool_calls:
            message = ChatMessage(
                role="assistant", content=turn.text, tool_calls=list(turn.tool_calls)
            )
            yield StreamDone(
                result=CompletionResult(
                    message=message,
                    stop_reason="tool_calls",
                    usage=_estimate_usage(request, turn.text or ""),
                )
            )
            return

        # A plain final answer: stream it word-by-word, then finish.
        text = turn.text or ""
        streamed = ""
        for chunk in _word_chunks(text):
            streamed += chunk
            yield StreamTextDelta(delta=chunk)
        message = ChatMessage(role="assistant", content=streamed or None)
        yield StreamDone(
            result=CompletionResult(
                message=message,
                stop_reason="end_turn",
                usage=_estimate_usage(request, streamed),
            )
        )


def _word_chunks(text: str) -> list[str]:
    """Split into whitespace-preserving chunks so re-joining reproduces the text."""
    if not text:
        return []
    parts = text.split(" ")
    return [p if i == len(parts) - 1 else p + " " for i, p in enumerate(parts)]


def _estimate_usage(request: CompletionRequest, completion: str) -> Usage:
    prompt = sum(len(content_text(m.content)) for m in request.messages) // 4
    comp = max(1, len(completion) // 4) if completion else 0
    return Usage(
        prompt_tokens=prompt, completion_tokens=comp, total_tokens=prompt + comp
    )
