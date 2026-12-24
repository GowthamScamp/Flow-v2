"""A run that was cut off, turned back into messages.

A run's messages are written when it ends. One whose process died before that (a crash,
a power cut, a forced shutdown) left only its events, so its question and everything it
had written were missing from the task, and "Resume" asked the model about a request it
had never read. The events hold all of it: this rebuilds what the end of the run would
have stored, with the last answer marked incomplete.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from ..agent.content import ContentPart, parts_from_json
from ..agent.context import fit_observation
from ..agent.events import ChatMessage, ToolCall

#: What the run was ended with (``SessionStore.interrupt_incomplete_runs``).
CUT_OFF_CODE = "backend_restarted"
#: Stands where the answer was not begun, so the task never ends on a question
#: with nothing after it.
CUT_OFF_TEXT = "Flow closed before this was finished."
_STEP_CUT_OFF = "ERROR: Flow closed before this step finished. Check what it changed."

#: The events a run's messages can be rebuilt from. The rest is live detail, and the
#: output of a long command is by far the most of it: left out where it is read.
EVENT_TYPES = (
    "prompt_started",
    "steer_accepted",
    "run_state",
    "context",
    "thinking_delta",
    "message_delta",
    "verification",
    "tool_started",
    "tool_completed",
)

#: As the harness keeps them (harness/core.py, settings' default window).
_MAX_REASONING = 200_000
_DEFAULT_WINDOW = 48_000


@dataclass
class _Round:
    """One model call: what it wrote, the tools it asked for and their answers."""

    text: list[str] = field(default_factory=list)
    reasoning: list[str] = field(default_factory=list)
    calls: dict[str, ToolCall] = field(default_factory=dict)
    results: dict[str, str] = field(default_factory=dict)


def _string(payload: dict[str, Any], key: str) -> str:
    value = payload.get(key)
    return value if isinstance(value, str) else ""


def _question(payload: dict[str, Any]) -> ChatMessage:
    text = _string(payload, "text")
    content: str | list[ContentPart] = text
    if stored := _string(payload, "content_parts"):
        try:
            content = parts_from_json(stored)
        except ValueError:
            # The words matter more than the reference to a file.
            content = text
    return ChatMessage(role="user", content=content)


class _Rebuilt:
    def __init__(self) -> None:
        self.messages: list[ChatMessage] = []
        self._round = _Round()
        self._typed: list[str] = []
        self._window = _DEFAULT_WINDOW
        self._checked = False

    def take(self, event_type: str, payload: dict[str, Any]) -> None:
        if event_type == "prompt_started":
            self.messages.append(_question(payload))
        elif event_type == "steer_accepted":
            # Read by the model at its next call, so it is placed there.
            self._typed.append(_string(payload, "text"))
        elif event_type == "run_state" and payload.get("state") == "calling_model":
            self._close_round()
            self._place_typed()
        elif event_type == "context":
            budget = payload.get("context_budget")
            if isinstance(budget, int) and budget > 0:
                self._window = budget
        elif event_type == "thinking_delta":
            self._round.reasoning.append(_string(payload, "delta"))
        elif event_type == "message_delta":
            self._round.text.append(_string(payload, "delta"))
        elif event_type == "verification" and not self._round.calls:
            # The project's checks come after an answer; what follows them is new.
            self._close_round()
            self._checked = True
        elif event_type == "tool_started" and _string(payload, "tool_call_id"):
            call_id = _string(payload, "tool_call_id")
            self._round.calls[call_id] = ToolCall(
                id=call_id,
                name=_string(payload, "name"),
                arguments=json.dumps(payload.get("arguments") or {}),
            )
        elif event_type == "tool_completed":
            call_id = _string(payload, "tool_call_id")
            self._round.results[call_id] = _string(payload, "summary")

    def _place_typed(self) -> None:
        self.messages += [
            ChatMessage(role="user", content=text) for text in self._typed if text
        ]
        self._typed.clear()

    def _close_round(self) -> str | None:
        """Store what the last model call came to; its thinking, if it was only that."""

        done, self._round = self._round, _Round()
        text = "".join(done.text)
        calls = list(done.calls.values())
        reasoning = "".join(done.reasoning)[:_MAX_REASONING] or None
        if not text.strip() and not calls:
            return reasoning
        checked, self._checked = self._checked, False
        last = self.messages[-1] if self.messages else None
        if (
            last is not None
            and last.role == "assistant"
            and not last.tool_calls
            and not calls
            and isinstance(last.content, str)
        ):
            # The rest of an answer the output limit had cut: one message, as it is
            # on screen. After the project's checks it is a new one, set apart.
            last.content += ("\n\n" if checked else "") + text
            return None
        self.messages.append(
            ChatMessage(
                role="assistant",
                content=text or None,
                tool_calls=calls,
                display_reasoning=reasoning,
            )
        )
        # A model's service refuses a request in which a call has no answer.
        self.messages += [
            ChatMessage(
                role="tool",
                content=fit_observation(
                    done.results.get(call.id, _STEP_CUT_OFF), self._window
                ),
                tool_call_id=call.id,
                name=call.name,
            )
            for call in calls
        ]
        return None

    def finish(self) -> list[ChatMessage]:
        only_thought = self._close_round()
        self._place_typed()
        if not self.messages:
            return []
        last = self.messages[-1]
        if last.role != "assistant" or last.tool_calls:
            last = ChatMessage(
                role="assistant", content=CUT_OFF_TEXT, display_reasoning=only_thought
            )
            self.messages.append(last)
        last.incomplete = True
        last.error_code = CUT_OFF_CODE
        return self.messages


def messages_from_events(
    events: Iterable[tuple[str, dict[str, Any]]],
) -> list[ChatMessage]:
    """The messages of a run cut off after these events; none if it had not begun."""

    rebuilt = _Rebuilt()
    for event_type, payload in events:
        rebuilt.take(event_type, payload)
    return rebuilt.finish()


def stored_events(
    conn: sqlite3.Connection, run_id: str
) -> Iterator[tuple[str, dict[str, Any]]]:
    """A run's events in order, each with the payload of its stored frame."""

    placeholders = ", ".join("?" for _ in EVENT_TYPES)
    for row in conn.execute(
        "SELECT event_type, payload_json FROM run_events WHERE run_id = ? "
        f"AND event_type IN ({placeholders}) ORDER BY sequence",
        (run_id, *EVENT_TYPES),
    ):
        try:
            frame = json.loads(row["payload_json"])
        except ValueError:
            continue
        payload = frame.get("payload") if isinstance(frame, dict) else None
        if isinstance(payload, dict):
            yield row["event_type"], payload


def cut_off_runs(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Interrupted runs of kept history that left no message, oldest first.

    A run saved in any part is left alone, and so is one with something later in its
    task: it could only be added after that, in the wrong place. Messages from before
    they named their run are told apart by when they were written.
    """

    return conn.execute(
        "SELECT r.id, r.session_id, "
        "(SELECT MAX(created_at) FROM run_events WHERE run_id = r.id) AS cut_off_at "
        "FROM runs AS r "
        "WHERE r.outcome = 'interrupted' AND r.retain_history = 1 "
        "AND EXISTS (SELECT 1 FROM run_events WHERE run_id = r.id) "
        "AND NOT EXISTS (SELECT 1 FROM messages AS m WHERE m.session_id = r.session_id "
        "AND (m.run_id = r.id "
        "OR (m.run_id IS NULL AND m.created_at > r.started_at) "
        "OR m.run_id IN (SELECT later.id FROM runs AS later "
        "WHERE later.session_id = r.session_id AND later.rowid > r.rowid))) "
        "ORDER BY r.rowid"
    ).fetchall()
