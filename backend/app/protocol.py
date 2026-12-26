"""Versioned browser protocol for local agent runs.

Clients connect to ``/api/v2/ws`` and receive this stable envelope so
reconnects, audits, approvals, and repeated tool calls can all be correlated
precisely.

``PROTOCOL_VERSION`` ("1.0") is retained because it is the version stamped on
persisted run rows written by earlier builds; replaying one of those must not
relabel it. Live connections always negotiate ``PROTOCOL_VERSION_V2``.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from .agent.events import AgentEvent
from .agent.serialize import usage_to_dict
from .errors import error_fields
from .text_safety import well_formed_json

PROTOCOL_VERSION = "1.0"
PROTOCOL_VERSION_V2 = "2.0"


@dataclass
class RunIdentity:
    session_id: str | None
    run_id: str | None = None
    turn_id: str | None = None
    sequence: int = 0
    protocol_version: str = PROTOCOL_VERSION

    def envelope(self, event_type: str, payload: dict[str, Any]) -> dict[str, Any]:
        if event_type == "error":
            # Startup errors precede _Connection, so normalize at the shared
            # envelope boundary as well as before durable run-event writes.
            payload = {
                **payload,
                **error_fields(payload.get("code"), payload.get("message")),
            }
        self.sequence += 1
        return {
            "version": self.protocol_version,
            "type": event_type,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "turn_id": self.turn_id,
            "sequence": self.sequence,
            "timestamp": time.time(),
            # A frame that cannot be encoded ends the run that sends it.
            "payload": well_formed_json(payload),
        }


def canonical_event_payloads(event: AgentEvent) -> list[tuple[str, dict[str, Any]]]:
    """Translate one internal event to one or more public v1 events."""
    if event.type == "state":
        lifecycle_state = {
            "idle": "queued",
            "calling_model": "planning",
            "running_tool": "executing",
            "awaiting_approval": "awaiting_approval",
            "done": "verifying",
            "stopped": "cancelled",
        }.get(event.state)
        events: list[tuple[str, dict[str, object]]] = [
            ("run_state", {"state": event.state})
        ]
        if lifecycle_state is not None:
            events.append(
                (
                    "task_progress",
                    {
                        "state": lifecycle_state,
                        "message": lifecycle_state.replace("_", " ").title(),
                    },
                )
            )
        return events
    if event.type == "text_delta":
        return [("message_delta", {"delta": event.delta})]
    if event.type == "reasoning_delta":
        # A separate wire event, not a flag on message_delta: clients that do not
        # know about it drop it (normalizeServerEvent returns null for unknown
        # types) and still render a correct answer, rather than splicing chain of
        # thought into the visible reply.
        return [("thinking_delta", {"delta": event.delta})]
    if event.type == "tool_call":
        return [
            (
                "tool_started",
                {
                    "tool_call_id": event.tool_call_id,
                    "name": event.name,
                    "arguments": event.args,
                },
            )
        ]
    if event.type == "tool_result":
        return [
            (
                "tool_output_delta",
                {
                    "tool_call_id": event.tool_call_id,
                    "name": event.name,
                    "delta": event.summary,
                    "stream": "result",
                },
            ),
            (
                "tool_completed",
                {
                    "tool_call_id": event.tool_call_id,
                    "name": event.name,
                    "ok": event.ok,
                    "summary": event.summary,
                    "duration_ms": event.duration_ms,
                    "decision": event.decision,
                    "decided_by": event.decided_by,
                    # For the window only: the model never sees it (3.0).
                    **({} if event.details is None else {"details": event.details}),
                },
            ),
        ]
    if event.type == "plan":
        return [
            (
                "plan_updated",
                {
                    "steps": [
                        {"text": step.text, "status": step.status}
                        for step in event.steps
                    ]
                },
            )
        ]
    if event.type == "usage":
        return [
            (
                "usage",
                {
                    "usage": usage_to_dict(event.usage),
                    "context_tokens": event.context_tokens,
                    "context_budget": event.context_budget,
                },
            )
        ]
    if event.type == "context":
        return [
            (
                "context",
                {
                    "input_tokens": event.input_tokens,
                    "output_reserve": event.output_reserve,
                    "context_budget": event.context_budget,
                    "estimated": event.estimated,
                },
            )
        ]
    if event.type == "context_summary":
        return [("context_summary", {"summary": event.summary, "source": event.source})]
    if event.type == "steer_read":
        return [("steer_read", {"count": event.count})]
    if event.type == "retry":
        return [
            (
                "run_state",
                {
                    "state": "retrying",
                    "attempt": event.attempt,
                    "max_attempts": event.max_attempts,
                    "delay_s": event.delay_s,
                    "reason": event.reason,
                },
            )
        ]
    if event.type == "error":
        return [("error", error_fields(event.code, event.message))]
    if event.type == "research":
        return [("research_update", {**event.data, "kind": event.kind})]
    # ``turn_end`` is emitted centrally by the connection as exactly one
    # ``run_completed`` after persistence has had a chance to finish.
    return []


__all__ = [
    "PROTOCOL_VERSION",
    "PROTOCOL_VERSION_V2",
    "RunIdentity",
    "canonical_event_payloads",
]
