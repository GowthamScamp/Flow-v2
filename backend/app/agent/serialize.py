"""
The wire contract between the loop and any frontend.

The loop yields ``AgentEvent`` dataclasses; a browser needs JSON. ``event_to_dict``
is the single place that maps each event to a plain, JSON-safe dict. The React
store mirrors these shapes exactly, so this function *is* the protocol — change a
field here and you change it on the wire.

Every payload carries its ``type`` (already on the event) so the client can switch
on it without guessing.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from .events import AgentEvent, Usage


def usage_to_dict(usage: Usage) -> dict[str, int | bool]:
    """Serialize usage, including reasoning tokens only when they are real.

    The key is omitted rather than sent as 0 when the provider does not report
    a split. A client seeing the key can trust it as an exact count; a client
    not seeing it knows to approximate and to say that it is approximating.
    Omission also keeps the payload identical for the providers that never
    report it, so existing consumers see no change at all.
    """

    payload: dict[str, int | bool] = {
        "prompt_tokens": usage.prompt_tokens,
        "completion_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
    }
    if usage.reasoning_tokens is not None:
        payload["reasoning_tokens"] = usage.reasoning_tokens
    if usage.cache_read_tokens is not None:
        payload["cache_read_tokens"] = usage.cache_read_tokens
    if usage.cache_write_tokens is not None:
        payload["cache_write_tokens"] = usage.cache_write_tokens
    if usage.estimated:
        payload["estimated"] = True
    return payload


def event_to_dict(event: AgentEvent) -> dict[str, Any]:
    """Serialize one agent event to a JSON-safe dict for the WebSocket.

    ``asdict`` handles every field for the simple events; ``UsageEvent`` carries a
    nested ``Usage`` dataclass, which ``asdict`` also flattens — but we spell it
    out so the nested shape is explicit and stable for the client.
    """
    if event.type == "usage":
        return {
            "type": "usage",
            "usage": usage_to_dict(event.usage),
            "context_tokens": event.context_tokens,
            "context_budget": event.context_budget,
        }
    if event.type == "plan":
        # A list of nested PlanStep dataclasses — spelled out for the same reason.
        return {
            "type": "plan",
            "steps": [{"text": s.text, "status": s.status} for s in event.steps],
        }
    # The high-frequency events are spelled out too. `asdict` recursively deep-copies
    # the dataclass, which is real machinery to pay per token on a streamed answer.
    if event.type == "text_delta":
        return {"type": "text_delta", "delta": event.delta}
    if event.type == "reasoning_delta":
        return {"type": "reasoning_delta", "delta": event.delta}
    if event.type == "state":
        return {"type": "state", "state": event.state}
    # tool_call / tool_result / retry / error / turn_end are low-frequency and flat.
    return asdict(event)
