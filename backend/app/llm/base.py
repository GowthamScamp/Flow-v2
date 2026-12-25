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

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from ..agent.content import DocumentPart, ImagePart, TextPart
from ..agent.events import ChatMessage, ToolCall, Usage
from .controls import ReasoningOptions
from .errors import ProviderErrorKind

# Why the model stopped generating:
#   "end_turn"   — a normal final answer, no tool call
#   "tool_calls" — the assistant wants to run one or more tools
#   "max_tokens" — the answer was cut off by the output limit (the loop
#                  continues it rather than ending the turn mid-sentence)
#   "error"      — transport/provider failure; ``error`` is set on the message
StopReason = Literal["end_turn", "tool_calls", "max_tokens", "error"]


class CacheHints(BaseModel):
    """Provider-neutral cache breakpoints; unsupported hints may be ignored."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    system: bool = False
    tools: bool = False
    last_user: bool = False


class NamedToolChoice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    name: str = Field(min_length=1, max_length=128)


ToolChoice = Literal["auto", "none", "required"] | NamedToolChoice


@dataclass
class CompletionRequest:
    messages: list[ChatMessage]
    tools: list[dict[str, Any]] = field(default_factory=list)
    temperature: float | None = None
    max_tokens: int | None = None
    reasoning: ReasoningOptions | None = None
    tool_choice: ToolChoice | None = None
    stop: list[str] = field(default_factory=list)
    cache_hints: CacheHints = field(default_factory=CacheHints)


@dataclass
class StreamTextDelta:
    delta: str
    type: Literal["text_delta"] = "text_delta"


@dataclass
class StreamReasoningDelta:
    """Partial chain-of-thought from a reasoning model.

    Kept separate from StreamTextDelta all the way to the UI so reasoning never
    becomes visible assistant content. Adapters may retain provider-native
    metadata transiently for a tool-call continuation, but AgentLoop discards
    it when the user turn ends.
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
    error_code: str | None = None
    error_kind: ProviderErrorKind | None = None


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

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]: ...


@runtime_checkable
class ThinkingControl(Protocol):
    """A client that says how its model thinks within a small output limit."""

    def bounded_thinking(
        self, chosen: ReasoningOptions | None
    ) -> tuple[ReasoningOptions | None, int]: ...


@runtime_checkable
class ThinkingCarrier(Protocol):
    """A client whose requests carry the thinking of a turn's earlier rounds."""

    def trim_thinking(self, request: CompletionRequest, input_tokens: int) -> bool:
        """Let go of the earlier rounds' thinking when a request of this size
        nearly fills the window; whether there was any."""
        ...


__all__ = [
    "CacheHints",
    "ChatMessage",
    "CompletionRequest",
    "CompletionResult",
    "DocumentPart",
    "ImagePart",
    "LLMClient",
    "NamedToolChoice",
    "ReasoningOptions",
    "StopReason",
    "StreamDone",
    "StreamEvent",
    "StreamReasoningDelta",
    "StreamRetry",
    "StreamTextDelta",
    "TextPart",
    "ThinkingCarrier",
    "ThinkingControl",
    "ToolCall",
    "ToolChoice",
    "Usage",
]
