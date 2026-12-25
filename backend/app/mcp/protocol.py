"""JSON-RPC 2.0 messages and the MCP shapes Flow reads (spec 2025-06-18).

Everything a server sends is untrusted: each reader here takes what it needs,
checks its type, bounds its size, and ignores the rest.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

#: The protocol version Flow asks for. A server may answer with another one it
#: supports; Flow accepts any in ``SUPPORTED_VERSIONS``.
PROTOCOL_VERSION = "2025-06-18"
SUPPORTED_VERSIONS = frozenset({"2025-06-18", "2025-03-26", "2024-11-05"})

CLIENT_INFO = {"name": "Flow", "version": "3.0"}

#: JSON-RPC error codes.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603

#: One message from a server may be at most this large.
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
#: A tool's description is cut to this before anything else sees it.
MAX_DESCRIPTION_CHARS = 2_000
#: A text part of a tool result is cut to this.
MAX_TEXT_CHARS = 200_000
#: At most this many tools are read from one server.
MAX_TOOLS = 500

Message = dict[str, Any]


class McpError(RuntimeError):
    """A server answered with an error, or broke the protocol."""

    def __init__(self, message: str, *, code: int = INTERNAL_ERROR) -> None:
        super().__init__(message)
        self.code = code


class McpTimeout(McpError):
    """A server did not answer in time."""


class McpClosed(McpError):
    """The connection ended: the server exited or the network went away."""


class SessionEnded(McpClosed):
    """A remote server no longer knows the session (it restarted, or the
    session ran out). It did nothing with the request: a new one may be tried."""


class CallRefused(McpError):
    """A remote server answered one tool call with HTTP 400. It says nothing of
    the others, and the call may have been carried out in part.
    ``about_session``: the answer reads as if the session were lost."""

    def __init__(self, message: str, *, about_session: bool) -> None:
        super().__init__(message)
        self.about_session = about_session


def request(request_id: int, method: str, params: dict[str, Any] | None) -> Message:
    message: Message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def notification(method: str, params: dict[str, Any] | None = None) -> Message:
    message: Message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    return message


def response(request_id: object, result: dict[str, Any]) -> Message:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(request_id: object, code: int, message: str) -> Message:
    return {
        "jsonrpc": "2.0",
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def encode(message: Message) -> bytes:
    """One message as a line of UTF-8 JSON, as the stdio transport sends it."""

    return (
        json.dumps(message, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    )


def decode(data: bytes | str) -> list[Message]:
    """The messages in one JSON-RPC payload: a message, or a batch of them.

    Raises ``McpError`` for anything that is not JSON-RPC 2.0.
    """

    if len(data) > MAX_MESSAGE_BYTES:
        raise McpError("The server sent a message larger than 16 MB.")
    try:
        value = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise McpError(f"The server sent text that is not JSON: {exc}") from exc
    items = value if isinstance(value, list) else [value]
    messages: list[Message] = []
    for item in items:
        if not isinstance(item, dict) or item.get("jsonrpc") != "2.0":
            raise McpError("The server sent a message that is not JSON-RPC 2.0.")
        messages.append(item)
    return messages


def error_of(message: Message) -> McpError | None:
    """The error a response carries, or None."""

    error = message.get("error")
    if error is None:
        return None
    if not isinstance(error, dict):
        return McpError("The server sent a malformed error.")
    code = error.get("code")
    text = error.get("message")
    return McpError(
        str(text)[:500] if text else "The server reported an error.",
        code=code if isinstance(code, int) else INTERNAL_ERROR,
    )


# ---- tools ---------------------------------------------------------------------


@dataclass(frozen=True)
class ToolHints:
    """What a server says a tool does (``annotations``). Hints are claims, not
    facts: Flow lets them make a tool stricter, never looser."""

    read_only: bool = False
    destructive: bool = True
    idempotent: bool = False
    open_world: bool = True


@dataclass(frozen=True)
class McpTool:
    name: str
    description: str
    input_schema: dict[str, Any]
    title: str = ""
    hints: ToolHints = field(default_factory=ToolHints)


def _hint(annotations: dict[str, Any], key: str, default: bool) -> bool:
    value = annotations.get(key)
    return value if isinstance(value, bool) else default


def parse_tool(value: object) -> McpTool | None:
    """One entry of ``tools/list``, or None when it is not a usable tool."""

    if not isinstance(value, dict):
        return None
    name = value.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 128:
        return None
    schema = value.get("inputSchema")
    if not isinstance(schema, dict) or schema.get("type", "object") != "object":
        schema = {"type": "object", "properties": {}}
    description = value.get("description")
    title = value.get("title")
    annotations = value.get("annotations")
    hints = ToolHints()
    if isinstance(annotations, dict):
        hints = ToolHints(
            read_only=_hint(annotations, "readOnlyHint", False),
            destructive=_hint(annotations, "destructiveHint", True),
            idempotent=_hint(annotations, "idempotentHint", False),
            open_world=_hint(annotations, "openWorldHint", True),
        )
        if not title and isinstance(annotations.get("title"), str):
            title = annotations["title"]
    return McpTool(
        name=name.strip(),
        description=(
            description[:MAX_DESCRIPTION_CHARS] if isinstance(description, str) else ""
        ),
        input_schema=schema,
        title=title[:200] if isinstance(title, str) else "",
        hints=hints,
    )


# ---- tool results --------------------------------------------------------------


@dataclass(frozen=True)
class TextContent:
    text: str
    type: Literal["text"] = "text"


@dataclass(frozen=True)
class ImageContent:
    data: str
    mime_type: str
    type: Literal["image"] = "image"


Content = TextContent | ImageContent


@dataclass(frozen=True)
class CallResult:
    content: tuple[Content, ...]
    is_error: bool = False
    structured: dict[str, Any] | None = None

    @property
    def text(self) -> str:
        """The text parts, one after the other, with a structured result when
        the server gave only that."""

        texts = [part.text for part in self.content if isinstance(part, TextContent)]
        if not texts and self.structured is not None:
            texts.append(
                json.dumps(self.structured, ensure_ascii=False)[:MAX_TEXT_CHARS]
            )
        return "\n".join(texts)

    @property
    def images(self) -> tuple[ImageContent, ...]:
        return tuple(part for part in self.content if isinstance(part, ImageContent))


_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})


def parse_call_result(value: object) -> CallResult:
    """A ``tools/call`` result. Unknown parts are named, not dropped silently."""

    if not isinstance(value, dict):
        raise McpError("The server's tool result is not an object.")
    parts: list[Content] = []
    content = value.get("content")
    for item in content if isinstance(content, list) else []:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind == "text" and isinstance(item.get("text"), str):
            parts.append(TextContent(item["text"][:MAX_TEXT_CHARS]))
        elif (
            kind == "image"
            and isinstance(item.get("data"), str)
            and item.get("mimeType") in _IMAGE_TYPES
        ):
            parts.append(ImageContent(item["data"], str(item["mimeType"])))
        elif kind == "resource" and isinstance(item.get("resource"), dict):
            resource = item["resource"]
            text = resource.get("text")
            uri = resource.get("uri", "")
            if isinstance(text, str):
                parts.append(TextContent(f"[{uri}]\n{text[:MAX_TEXT_CHARS]}"))
            else:
                parts.append(TextContent(f"[A resource: {str(uri)[:500]}]"))
        elif kind == "resource_link":
            parts.append(TextContent(f"[A link: {str(item.get('uri', ''))[:500]}]"))
        else:
            parts.append(TextContent(f"[A {str(kind)[:40]} part Flow does not read.]"))
    structured = value.get("structuredContent")
    return CallResult(
        content=tuple(parts),
        is_error=value.get("isError") is True,
        structured=structured if isinstance(structured, dict) else None,
    )


__all__ = [
    "CLIENT_INFO",
    "INTERNAL_ERROR",
    "INVALID_PARAMS",
    "INVALID_REQUEST",
    "MAX_TOOLS",
    "METHOD_NOT_FOUND",
    "PARSE_ERROR",
    "PROTOCOL_VERSION",
    "SUPPORTED_VERSIONS",
    "CallResult",
    "Content",
    "ImageContent",
    "McpClosed",
    "McpError",
    "McpTimeout",
    "McpTool",
    "Message",
    "SessionEnded",
    "TextContent",
    "ToolHints",
    "decode",
    "encode",
    "error_of",
    "error_response",
    "notification",
    "parse_call_result",
    "parse_tool",
    "request",
    "response",
]
