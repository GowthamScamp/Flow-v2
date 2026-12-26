"""
The shared vocabulary of the loop: chat messages (what we send the model and
persist) and agent events (what the loop yields to whatever is driving it — the
CLI harness now, a WebSocket in Phase 7).

Both modes (coding, research) and every frontend speak these same types, so the
loop never needs to know who is consuming it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from .content import MessageContent

Role = Literal["system", "user", "assistant", "tool"]


@dataclass
class ToolCall:
    """A tool invocation the model asked for."""

    id: str
    name: str
    # Arguments as a JSON string exactly as the model produced them. Kept as a
    # string (not a parsed dict) so a malformed call round-trips to the model as
    # an error instead of crashing the loop at parse time.
    arguments: str


@dataclass
class ChatMessage:
    """One entry in the conversation. Mirrors the OpenAI/Anthropic wire shape.

    Invariant (enforced by the loop): every ``role == "tool"`` message must be
    immediately preceded by the ``assistant`` message whose ``tool_calls``
    carries the matching ``tool_call_id`` — otherwise a real backend rejects the
    request. We keep the pairing intact when we build history.
    """

    role: Role
    content: MessageContent = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Set only on role == "tool": which tool_call this observation answers.
    tool_call_id: str | None = None
    # Set only on role == "tool": the tool's name, for display/debugging.
    name: str | None = None
    # Provider-native reasoning is transient tool-loop state. Adapters attach it
    # to an assistant response so the next request can faithfully continue a
    # tool call, but AgentLoop clears it when the user turn ends and the memory
    # store deliberately has no columns for either field.
    provider_reasoning: str | None = None
    provider_reasoning_details: list[dict[str, Any]] = field(default_factory=list)
    # Durable answer outcome; never sent as provider-native request fields.
    incomplete: bool = False
    error_code: str | None = None
    # The thinking the reader watched stream before this answer (B-041). Kept
    # for the transcript only: adapters never read it, so it is not replayed.
    display_reasoning: str | None = None


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    # Only ever set when the provider reports it (OpenAI-compatible services
    # send completion_tokens_details.reasoning_tokens). Left None rather than 0
    # so "the provider does not tell us" stays distinguishable from "it thought
    # for zero tokens" -- the UI shows an approximation for the former and says
    # so. Ollama folds thinking into eval_count and reports no split.
    reasoning_tokens: int | None = None
    # None is unknown, distinct from a provider-reported zero cache hit.
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    estimated: bool = False
    # Seconds the server spent reading the prompt and writing the reply, when
    # it reports them (Ollama does). Local measurement only: never on the wire.
    prompt_seconds: float | None = None
    output_seconds: float | None = None


# ---- Events the loop yields -------------------------------------------------
# Plain dataclasses (not a tagged union type) — each has a distinct class, and
# consumers match on isinstance. A `type` string is included on each so they
# serialize cleanly to JSON for the WebSocket later.

AgentState = Literal[
    "idle",
    "calling_model",
    "awaiting_approval",
    "running_tool",
    "stopped",
    "done",
]


@dataclass
class PlanStep:
    """One item in the agent's live plan checklist."""

    text: str
    # "pending" -> not started, "active" -> in progress, "done" -> complete.
    status: Literal["pending", "active", "done"] = "pending"


@dataclass
class StateEvent:
    state: AgentState
    type: Literal["state"] = "state"


@dataclass
class TextDeltaEvent:
    delta: str
    type: Literal["text_delta"] = "text_delta"


@dataclass
class ReasoningDeltaEvent:
    delta: str
    type: Literal["reasoning_delta"] = "reasoning_delta"


@dataclass
class ToolCallEvent:
    name: str
    args: dict[str, Any]
    # Stable correlation with the provider call, persisted history, audit log,
    # and UI trace. Repeated calls to the same tool are otherwise ambiguous.
    tool_call_id: str = ""
    type: Literal["tool_call"] = "tool_call"


@dataclass
class ToolResultEvent:
    name: str
    ok: bool
    summary: str
    tool_call_id: str = ""
    duration_ms: int = 0
    decision: str = "policy_allow"
    decided_by: str = "policy"
    #: The tool's structured details, for the window only (ToolResult.details).
    details: dict[str, Any] | None = None
    type: Literal["tool_result"] = "tool_result"


@dataclass
class UsageEvent:
    usage: Usage
    context_tokens: int
    context_budget: int
    type: Literal["usage"] = "usage"


@dataclass
class ContextEvent:
    input_tokens: int
    output_reserve: int
    context_budget: int
    estimated: bool
    type: Literal["context"] = "context"


@dataclass
class ContextSummaryEvent:
    summary: str
    source: Literal["model", "fallback"]
    type: Literal["context_summary"] = "context_summary"


@dataclass
class SteeringReadEvent:
    """The model reads what was typed during the run: ``count`` messages, oldest first.

    Sent as they join the history. Until then the window shows them as waiting,
    below an answer that is still being written.
    """

    count: int
    type: Literal["steer_read"] = "steer_read"


@dataclass
class RetryEvent:
    """A transient provider failure is being retried — surfaced, never swallowed,
    so a backing-off run is visibly *retrying* rather than apparently frozen."""

    attempt: int
    max_attempts: int
    delay_s: float
    reason: str
    type: Literal["retry"] = "retry"


@dataclass
class ErrorEvent:
    message: str
    code: str = "run_error"
    type: Literal["error"] = "error"


@dataclass
class PlanEvent:
    """The agent's current plan, republished whenever it changes. The UI renders
    it as a live checklist that ticks off as steps complete."""

    steps: list[PlanStep]
    type: Literal["plan"] = "plan"


@dataclass
class TurnEndEvent:
    # ``stopped`` is set when the turn ended because the user hit Stop, so the UI
    # can distinguish a cancelled turn from a completed one.
    stopped: bool = False
    type: Literal["turn_end"] = "turn_end"


@dataclass
class ResearchEvent:
    """A research pipeline update: stage, plan, worker, verification...

    ``kind`` names the update and ``data`` carries its fields; the wire event
    is ``research_update`` with both flattened into the payload.
    """

    kind: str
    data: dict[str, Any] = field(default_factory=dict)
    type: Literal["research"] = "research"


AgentEvent = (
    StateEvent
    | TextDeltaEvent
    | ReasoningDeltaEvent
    | ToolCallEvent
    | ToolResultEvent
    | UsageEvent
    | ContextEvent
    | ContextSummaryEvent
    | PlanEvent
    | SteeringReadEvent
    | RetryEvent
    | ErrorEvent
    | TurnEndEvent
    | ResearchEvent
)
