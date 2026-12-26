"""One wire shape for a restored message, shared by REST and the WebSocket.

Deliberately not the full ``ChatMessage``: the browser needs who said what,
which tools ran and with what, where the message sits among its branches, the
thinking that preceded an answer, and which files were attached.

``tool_call_id`` and the call ``arguments`` are both load-bearing. Without the
id the UI can only pair a result to its call by *tool name*, which silently
mis-attributes results whenever the same tool is called more than once — the
normal case for a coding agent. Without the arguments a restored card renders
as a bare ``read_file()``, so the user cannot even see the mistake.
"""

from __future__ import annotations

from typing import Any

from .agent.content import content_text
from .agent.events import ChatMessage
from .agent.verify import is_feedback
from .attachments import attachment_wire, display_text, references_in
from .harness.core import RAN_HINT
from .memory.catalog import AttachmentRow
from .memory.tree import PathEntry


def _failed(result: str) -> bool:
    """Whether a stored tool result was a failure, as the live card showed it.

    The row keeps what the model read, which says so in one of two ways: a call
    that did not work starts with ``ERROR:``, and one that ran and reported a
    failure (a failing test) ends with what to do about that.
    """

    return result.startswith("ERROR: ") or result.endswith(RAN_HINT)


def message_wire(
    message: ChatMessage,
    *,
    seq: int | None = None,
    branch_index: int = 0,
    branch_count: int = 1,
    sibling_seqs: tuple[int, ...] = (),
    reasoning: str | None = None,
    attachments: dict[str, AttachmentRow] | None = None,
    run_id: str | None = None,
) -> dict[str, Any]:
    text = (
        display_text(message.content)
        if message.role == "user"
        else (content_text(message.content) if message.content is not None else None)
    )
    wire: dict[str, Any] = {
        "role": message.role,
        "content": text,
        "name": message.name,
        "incomplete": message.incomplete,
        "error_code": message.error_code,
        "tool_call_id": message.tool_call_id,
        "tool_calls": [
            {"id": call.id, "name": call.name, "arguments": call.arguments}
            for call in message.tool_calls
        ],
    }
    if message.role == "tool" and _failed(text or ""):
        # Only when it failed: a card restored without this reads as done.
        wire["ok"] = False
    if seq is not None:
        wire["seq"] = seq
    if branch_count > 1:
        wire["branch"] = {
            "index": branch_index,
            "count": branch_count,
            "siblings": list(sibling_seqs),
        }
    if reasoning:
        wire["reasoning"] = reasoning
    if run_id and message.role in ("user", "assistant"):
        # The run a prompt started, whose usage its answer shows; and the run that
        # wrote an answer, which is a later one when research was resumed.
        wire["run_id"] = run_id
    if message.role == "user":
        known = attachments or {}
        files = [
            attachment_wire(row)
            for attachment_id in references_in(message.content)
            if (row := known.get(attachment_id)) is not None
        ]
        if files:
            wire["attachments"] = files
    return wire


def _typed_by_user(message: ChatMessage) -> bool:
    """A prompt or something typed mid-run: what Edit and Rewind can go back to.

    The checks' output goes to the model as a user message too. Taken for the
    prompt, an edit started after it and left the original request in place.
    """

    return message.role == "user" and not (
        isinstance(message.content, str) and is_feedback(message.content)
    )


def last_prompt_wire(path: list[PathEntry]) -> dict[str, Any] | None:
    """Where the newest prompt landed in the tree, for ``turn_persisted``."""

    entry = next(
        (item for item in reversed(path) if _typed_by_user(item.message)), None
    )
    if entry is None:
        return None
    payload: dict[str, Any] = {"user_seq": entry.seq}
    if entry.run_id:
        payload["run_id"] = entry.run_id
    if entry.branch_count > 1:
        payload["branch"] = {
            "index": entry.branch_index,
            "count": entry.branch_count,
            "siblings": list(entry.sibling_seqs),
        }
    return payload


def path_wire(
    path: list[PathEntry], attachments: dict[str, AttachmentRow] | None = None
) -> list[dict[str, Any]]:
    return [
        message_wire(
            entry.message,
            seq=entry.seq,
            branch_index=entry.branch_index,
            branch_count=entry.branch_count,
            sibling_seqs=entry.sibling_seqs,
            reasoning=entry.reasoning,
            attachments=attachments,
            run_id=entry.run_id,
        )
        for entry in path
        if entry.message.role in ("assistant", "tool")
        or _typed_by_user(entry.message)
        # An earlier build could start an edit at the checks' output. Then it carries
        # the arrows between the versions, and hiding it hid the way to the others.
        or (entry.message.role == "user" and entry.branch_count > 1)
    ]
