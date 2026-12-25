"""Conversations out of and back into the app.

Markdown is for reading: the branch on screen, prompts and answers, with tool
calls named but not dumped. Word, PDF and HTML files are made from it
(``reports.py``). JSON is for moving a conversation between installs:
format ``flow/1`` keeps every branch, which one was active, the kept
thinking, and the names and sizes of attached files (never their bytes, and
never anything secret: provider snapshots and credentials are not exported).

Import validates the whole document before writing anything, gives every row a
new id, and keeps the tree shape.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent.content import TextPart, content_text
from .agent.events import ChatMessage, ToolCall
from .agent.verify import is_feedback
from .attachments import display_text, references_in
from .memory.catalog import AttachmentRow
from .memory.db import SessionRow
from .memory.tree import PathEntry, TreeEntry
from .reports import Block, parse_blocks, typed_block

FORMAT = "flow/1"
MAX_IMPORT_MESSAGES = 20_000
_INTERRUPTED = "This answer was interrupted."
#: The line a code block in Markdown begins or ends with, and what else is on it.
_FENCE = re.compile(r" {0,3}(`{3,}(?!.*`)|~{3,})(.*)")


class ConversationImportError(ValueError):
    """The document is not a task or session this app can import."""


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExportedCall(_Strict):
    id: str = Field(max_length=200)
    name: str = Field(max_length=200)
    arguments: str = Field(max_length=2_000_000)


class ExportedAttachment(_Strict):
    filename: str = Field(max_length=255)
    media_type: str = Field(max_length=120)
    kind: str = Field(max_length=16)
    byte_size: int = Field(ge=0)


class ExportedMessage(_Strict):
    seq: int = Field(ge=0)
    parent: int | None = Field(default=None, ge=0)
    role: Literal["user", "assistant", "tool"]
    content: str | None = Field(default=None, max_length=10_000_000)
    tool_calls: list[ExportedCall] = Field(default_factory=list, max_length=256)
    tool_call_id: str | None = Field(default=None, max_length=200)
    name: str | None = Field(default=None, max_length=200)
    incomplete: bool = False
    error_code: str | None = Field(default=None, max_length=120)
    reasoning: str | None = Field(default=None, max_length=1_000_000)
    attachments: list[ExportedAttachment] = Field(default_factory=list, max_length=32)


class ExportedSession(_Strict):
    title: str = Field(default="", max_length=200)
    mode: Literal["chat", "coding", "research"] = "chat"
    created_at: float | None = None
    settings: dict[str, Any] | None = None


class ExportedConversation(_Strict):
    #: open-friday/1: exports written before the product was renamed; the
    #: same format.
    format: Literal["flow/1", "open-friday/1"]
    exported_at: float
    session: ExportedSession
    active_leaf: int | None = None
    messages: list[ExportedMessage] = Field(max_length=MAX_IMPORT_MESSAGES)


def _mode(value: str) -> Literal["chat", "coding", "research"]:
    if value == "coding":
        return "coding"
    if value == "research":
        return "research"
    return "chat"


def export_json(
    session: SessionRow,
    entries: list[TreeEntry],
    leaf: int | None,
    attachments: dict[str, AttachmentRow],
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = []
    for entry in entries:
        message = entry.message
        if message.role == "system":
            continue
        messages.append(
            ExportedMessage(
                seq=entry.seq,
                parent=entry.parent_seq,
                role=message.role,
                content=display_text(message.content),
                tool_calls=[
                    ExportedCall(id=call.id, name=call.name, arguments=call.arguments)
                    for call in message.tool_calls
                ],
                tool_call_id=message.tool_call_id,
                name=message.name,
                incomplete=message.incomplete,
                error_code=message.error_code,
                reasoning=entry.reasoning,
                attachments=[
                    ExportedAttachment(
                        filename=row.filename,
                        media_type=row.media_type,
                        kind=row.kind,
                        byte_size=row.byte_size,
                    )
                    for attachment_id in references_in(message.content)
                    if (row := attachments.get(attachment_id)) is not None
                ],
            ).model_dump(mode="json", exclude_defaults=True)
        )
    return ExportedConversation(
        format=FORMAT,
        exported_at=time.time(),
        session=ExportedSession(
            title=session.title,
            mode=_mode(session.mode),
            created_at=session.created_at,
            settings=session.settings,
        ),
        active_leaf=leaf,
        messages=[ExportedMessage.model_validate(item) for item in messages],
    ).model_dump(mode="json")


def export_title(session: SessionRow) -> str:
    return session.title or ("Session" if session.mode == "coding" else "Task")


def export_markdown(
    session: SessionRow,
    path: list[PathEntry],
    attachments: dict[str, AttachmentRow],
) -> str:
    return f"# {export_title(session)}\n\n{export_body(path, attachments)}"


def _parts(
    path: list[PathEntry], attachments: dict[str, AttachmentRow]
) -> Iterator[tuple[Literal["speaker", "typed", "answer", "note"], str]]:
    """The conversation in the order it is read: who speaks, what the user typed, what
    Flow wrote in Markdown, and what is to be said about either."""

    answering = False
    for entry in path:
        message = entry.message
        if isinstance(message.content, str) and (
            message.role == "user" and is_feedback(message.content)
        ):
            # The project's checks, sent back to the model: nobody typed them, and
            # the answer goes on after them, as it does on screen.
            continue
        if message.role == "user":
            answering = False
            yield "speaker", "You"
            yield "typed", (display_text(message.content) or "").strip()
            names = [
                row.filename
                for attachment_id in references_in(message.content)
                if (row := attachments.get(attachment_id)) is not None
            ]
            if names:
                yield "note", "Attached: " + ", ".join(f"`{name}`" for name in names)
        elif message.role == "assistant":
            text = content_text(message.content).strip()
            if (text or message.tool_calls) and not answering:
                # Once for the whole answer: a session has a message for each step.
                answering = True
                yield "speaker", "Flow"
            if text:
                yield "answer", text
            for call in message.tool_calls:
                yield "note", f"> Used tool `{call.name}`"
            if message.incomplete:
                yield "note", f"> _{_INTERRUPTED}_"


def _with_its_code_closed(text: str) -> str:
    """An answer stopped inside a code block, with the block ended.

    Left open, it takes everything after it into the block.
    """

    fence = ""
    for line in text.splitlines():
        if (mark := _FENCE.match(line)) is None:
            continue
        if not fence:
            fence = mark[1]
        elif mark[1].startswith(fence) and not mark[2].strip():
            fence = ""
    return f"{text}\n{fence}" if fence else text


def export_body(path: list[PathEntry], attachments: dict[str, AttachmentRow]) -> str:
    """The conversation in Markdown, without its title."""

    lines: list[str] = []
    for kind, text in _parts(path, attachments):
        if kind == "answer":
            text = _with_its_code_closed(text)
        lines += [f"## {text}" if kind == "speaker" else text, ""]
    return "\n".join(lines).rstrip() + "\n"


def export_blocks(
    path: list[PathEntry], attachments: dict[str, AttachmentRow]
) -> list[Block]:
    """The same for a document, which sets the title itself.

    Each answer is read by itself: one that was stopped inside a code block took
    everything after it into that block. What the user typed is no Markdown.
    """

    blocks: list[Block] = []
    for kind, text in _parts(path, attachments):
        if kind == "speaker":
            blocks.append(Block("heading", text, level=2))
        elif kind == "typed":
            blocks.append(typed_block(text))
        elif text == f"> _{_INTERRUPTED}_":
            # Documents do not read underscores as "in italics".
            blocks.append(Block("quote", _INTERRUPTED))
        else:
            blocks += parse_blocks(text)
    return blocks


def parse_import(document: dict[str, Any]) -> ExportedConversation:
    try:
        parsed = ExportedConversation.model_validate(document)
    except ValidationError as exc:
        raise ConversationImportError(
            "This file is not a task or session exported by Flow as JSON "
            f"({exc.error_count()} problems found)."
        ) from exc
    seen: set[int] = set()
    for message in parsed.messages:
        if message.seq in seen:
            raise ConversationImportError(f"Message {message.seq} appears twice.")
        if message.parent is not None and message.parent not in seen:
            raise ConversationImportError(
                f"Message {message.seq} comes before the message it answers."
            )
        seen.add(message.seq)
    if parsed.active_leaf is not None and parsed.active_leaf not in seen:
        raise ConversationImportError("The active branch points at a missing message.")
    return parsed


def import_entries(parsed: ExportedConversation) -> list[TreeEntry]:
    entries: list[TreeEntry] = []
    for item in parsed.messages:
        content: str | list[Any] | None = item.content
        if item.attachments and item.role == "user":
            # Bytes are never exported; say what was attached so the text the
            # answers refer to still makes sense.
            note = "\n".join(
                f"[Attached in the original conversation: {attachment.filename}]"
                for attachment in item.attachments
            )
            content = [TextPart(text=f"{item.content or ''}\n{note}".strip())]
        entries.append(
            TreeEntry(
                message=ChatMessage(
                    role=item.role,
                    content=content,
                    tool_calls=[
                        ToolCall(id=call.id, name=call.name, arguments=call.arguments)
                        for call in item.tool_calls
                    ],
                    tool_call_id=item.tool_call_id,
                    name=item.name,
                    incomplete=item.incomplete,
                    error_code=item.error_code,
                ),
                seq=item.seq,
                parent_seq=item.parent,
                reasoning=item.reasoning,
            )
        )
    return entries
