"""
The model-agnostic LLM seam. The loop only ever talks to ``LLMClient.stream``;
any provider that yields these stream events plugs in without the loop changing.
The development mock and all three production adapters satisfy this protocol.

A single streaming call yields any number of ``StreamTextDelta`` events (partial
assistant text) and ends with exactly one ``StreamDone`` carrying the final
assistant message, a stop reason, and — when the provider reports it — real token
usage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal, Protocol, runtime_checkable

from ..agent.events import ChatMessage, ToolCall, Usage

# Why the model stopped generating:
#   "end_turn"   — a normal final answer, no tool call
#   "tool_calls" — the assistant wants to run one or more tools
#   "error"      — transport/provider failure; ``error`` is set on the message
StopReason = Literal["end_turn", "tool_calls", "error"]


@dataclass
class CompletionRequest:
    messages: list[ChatMessage]
    tools: list[dict[str, Any]] = field(default_factory=list)
    temperature: float | None = None
    max_tokens: int | None = None


@dataclass
class StreamTextDelta:
    delta: str
    type: Literal["text_delta"] = "text_delta"


@dataclass
class StreamReasoningDelta:
    """Partial chain-of-thought from a reasoning model.

    Kept separate from StreamTextDelta all the way to the UI for one reason
    that matters beyond presentation: reasoning must never be appended to the
    assistant message, or it would be replayed back to the model as context on
    the next turn -- which providers explicitly say not to do, and which would
    burn the context window on text the user never asked to keep.
    """

    delta: str
    type: Literal["reasoning_delta"] = "reasoning_delta"


@dataclass
class CompletionResult:
    """The final assistant message plus metadata, delivered in StreamDone."""

    message: ChatMessage
    stop_reason: StopReason
    usage: Usage | None = None
    # Set only when stop_reason == "error".
    error: str | None = None


@dataclass
class StreamRetry:
    """A transient failure is being retried after ``delay_s``.

    Emitted so a retry is *visible* rather than silent: a user watching a run
    stall deserves to know the provider hiccuped and we're backing off, not that
    the app froze. The loop forwards it; it never affects the conversation.
    """

    attempt: int
    max_attempts: int
    delay_s: float
    reason: str
    type: Literal["retry"] = "retry"


@dataclass
class StreamDone:
    result: CompletionResult
    type: Literal["done"] = "done"


StreamEvent = StreamTextDelta | StreamReasoningDelta | StreamRetry | StreamDone


@runtime_checkable
class LLMClient(Protocol):
    """Anything that can stream a completion. Structural — no base class needed."""

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        ...


__all__ = [
    "CompletionRequest",
    "CompletionResult",
    "StreamTextDelta",
    "StreamReasoningDelta",
    "StreamRetry",
    "StreamDone",
    "StreamEvent",
    "StopReason",
    "LLMClient",
    "ChatMessage",
    "ToolCall",
    "Usage",
]
