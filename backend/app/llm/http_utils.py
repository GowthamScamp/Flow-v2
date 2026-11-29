"""Pure translation helpers shared by HTTP-based chat providers."""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import Any

from ..agent.content import (
    ContentPart,
    DocumentPart,
    ImagePart,
    TextPart,
    content_text,
)
from ..agent.events import ChatMessage, ToolCall
from .errors import ProviderError


class ProviderProtocolError(RuntimeError):
    pass


def token_count(value: object) -> int | None:
    """Accept exact nonnegative JSON integers, never coercing bools/fractions."""
    return value if type(value) is int and 0 <= value <= 2**53 - 1 else None


@dataclass(frozen=True)
class ProviderErrorDetails:
    """Bounded, non-secret fields extracted from a provider error envelope."""

    message: str
    status_code: int | None = None
    error_type: str | None = None
    provider_code: str | None = None


def json_object(value: str) -> dict[str, Any]:
    if not value or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except json.JSONDecodeError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def to_openai_messages(
    messages: list[ChatMessage],
    *,
    ollama: bool = False,
    tool_images_inline: bool = False,
) -> list[dict[str, Any]]:
    """Messages in the Chat Completions shape, or Ollama's when ``ollama``.

    A tool's images (screenshots) do not stay in its ``tool`` message:
    OpenAI-compatible APIs reject images there, and Ollama may ignore them.
    The tool message keeps only its text, and right after the last tool
    message of the round one user message carries the images, each group
    labelled "Screenshot from <tool>:". ``tool_images_inline`` keeps them in
    the tool message instead, for a provider known to accept them there.

    A request without images in a tool message is serialised exactly as it
    was before tools could return images.
    """

    out: list[dict[str, Any]] = []
    # The images taken out of the current run of tool messages, with labels,
    # waiting for the run to end.
    moved: list[ContentPart] = []
    for message in messages:
        if moved and message.role != "tool":
            out.append(_wire_message(ChatMessage(role="user", content=moved), ollama))
            moved = []
        if (
            message.role == "tool"
            and isinstance(message.content, list)
            and not tool_images_inline
        ):
            # Only text stays: what a provider accepts in a tool message.
            media = [part for part in message.content if not isinstance(part, TextPart)]
            if media:
                moved.append(
                    TextPart(text=f"Screenshot from {message.name or 'a tool'}:")
                )
                moved.extend(media)
            message = replace(message, content=content_text(message.content))
        out.append(_wire_message(message, ollama))
    if moved:
        out.append(_wire_message(ChatMessage(role="user", content=moved), ollama))
    return out


def _wire_message(message: ChatMessage, ollama: bool) -> dict[str, Any]:
    """One message on the wire, as it is written whatever comes around it."""

    item: dict[str, Any] = {"role": message.role, "content": message.content or ""}
    if isinstance(message.content, list):
        parts: list[dict[str, Any]] = []
        images: list[str] = []
        for part in message.content:
            if isinstance(part, TextPart):
                parts.append({"type": "text", "text": part.text})
                continue
            if part.data is None:
                raise ProviderError(
                    "Attachment sources must be resolved before inference.",
                    kind="invalid_request",
                )
            if isinstance(part, ImagePart):
                images.append(part.data)
                parts.append(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{part.media_type};base64,{part.data}",
                            "detail": part.detail,
                        },
                    }
                )
            elif isinstance(part, DocumentPart):
                if ollama:
                    raise ProviderError(
                        "Ollama does not accept PDF inputs; "
                        "extract document text first.",
                        kind="invalid_request",
                    )
                parts.append(
                    {
                        "type": "file",
                        "file": {
                            "filename": part.filename,
                            "file_data": (f"data:{part.media_type};base64,{part.data}"),
                        },
                    }
                )
        item["content"] = content_text(message.content) if ollama else parts
        if ollama and images:
            item["images"] = images
    if message.role == "assistant" and message.tool_calls:
        calls: list[dict[str, Any]] = []
        for index, call in enumerate(message.tool_calls):
            function: dict[str, Any] = {
                "name": call.name,
                "arguments": json_object(call.arguments) if ollama else call.arguments,
            }
            if ollama:
                function["index"] = index
            wire_call: dict[str, Any] = {"type": "function", "function": function}
            if call.id and not ollama:
                wire_call["id"] = call.id
            calls.append(wire_call)
        item["tool_calls"] = calls
        if ollama and message.provider_reasoning:
            item["thinking"] = message.provider_reasoning
        elif not ollama and message.provider_reasoning_details:
            # OpenRouter requires the structured details to be returned
            # unchanged for tool-call continuation, including signatures.
            item["reasoning_details"] = message.provider_reasoning_details
        elif not ollama and message.provider_reasoning:
            # OpenRouter accepts the normalized `reasoning` spelling on
            # assistant messages.
            item["reasoning"] = message.provider_reasoning
    elif message.role == "tool":
        if message.tool_call_id and not ollama:
            item["tool_call_id"] = message.tool_call_id
        if ollama and message.name:
            item["tool_name"] = message.name
    return item


def to_openai_tools(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for tool in tools:
        converted.append(
            {
                "type": "function",
                "function": {
                    "name": tool["name"],
                    "description": tool.get("description", ""),
                    "parameters": tool.get(
                        "parameters", {"type": "object", "properties": {}}
                    ),
                },
            }
        )
    return converted


@dataclass
class _AccumulatedCall:
    id: str | None = None
    name: str = ""
    argument_fragments: list[str] = field(default_factory=list)
    argument_object: dict[str, Any] | None = None


class ToolCallAccumulator:
    """Accumulate streamed function names and JSON argument fragments by index."""

    def __init__(
        self,
        *,
        id_prefix: str = "call",
        max_calls: int = 128,
        max_argument_chars: int = 2_000_000,
    ) -> None:
        self._calls: dict[int, _AccumulatedCall] = {}
        self._id_prefix = id_prefix
        self._max_calls = max(1, max_calls)
        self._max_argument_chars = max(1_024, max_argument_chars)
        self._argument_chars = 0

    def add(self, raw_calls: list[Any]) -> None:
        for position, raw in enumerate(raw_calls):
            if not isinstance(raw, dict):
                continue
            function = raw.get("function")
            if not isinstance(function, dict):
                function = raw
            raw_index = raw.get("index", function.get("index", position))
            try:
                index = int(raw_index) if raw_index is not None else position
            except (TypeError, ValueError):
                index = position
            if index not in self._calls and len(self._calls) >= self._max_calls:
                raise ProviderProtocolError(
                    "provider exceeded the streamed tool-call limit"
                )
            state = self._calls.setdefault(index, _AccumulatedCall())
            if raw.get("id"):
                state.id = str(raw["id"])[:512]
            name = function.get("name")
            if name:
                fragment = str(name)
                if not state.name:
                    state.name = fragment
                elif fragment != state.name:
                    state.name += fragment
                if len(state.name) > 512:
                    raise ProviderProtocolError(
                        "provider tool name exceeded 512 characters"
                    )
            arguments = function.get("arguments")
            if isinstance(arguments, dict):
                argument_size = len(
                    json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))
                )
                self._consume_arguments(argument_size)
                if state.argument_object is None:
                    state.argument_object = {}
                state.argument_object.update(arguments)
            elif arguments is not None:
                fragment = str(arguments)
                self._consume_arguments(len(fragment))
                state.argument_fragments.append(fragment)

    def _consume_arguments(self, amount: int) -> None:
        self._argument_chars += max(0, amount)
        if self._argument_chars > self._max_argument_chars:
            raise ProviderProtocolError(
                "provider exceeded the 2 MB streamed tool-argument limit"
            )

    def finish(self) -> list[ToolCall]:
        calls: list[ToolCall] = []
        for index, state in sorted(self._calls.items()):
            arguments = "".join(state.argument_fragments)
            if not arguments:
                arguments = json.dumps(
                    state.argument_object or {}, separators=(",", ":")
                )
            calls.append(
                ToolCall(
                    id=state.id or f"{self._id_prefix}_{index + 1}",
                    name=state.name,
                    arguments=arguments,
                )
            )
        return calls


def provider_error_details(payload: Any, *, fallback: str) -> ProviderErrorDetails:
    """Extract typed error fields without serializing headers or whole metadata.

    OpenRouter and several OpenAI-compatible services return failures inside an
    HTTP-200 SSE event.  The stable category is commonly nested under
    ``error.metadata.error_type`` while the upstream code is stored separately.
    Keeping only these allowlisted scalar fields prevents a provider from
    reflecting prompts, credentials, or large debugging objects into the UI.
    """

    message: str | None = None
    status_code: int | None = None
    error_type: str | None = None
    provider_code: str | None = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            candidate = error.get("message") or error.get("detail")
            message = str(candidate) if candidate else None
            raw_error_code = error.get("status") or error.get("code")
            status_code = _http_status(raw_error_code)
            metadata = error.get("metadata")
            if isinstance(metadata, dict):
                error_type = _bounded_label(metadata.get("error_type"))
                provider_code = _bounded_label(metadata.get("provider_code"))
            error_type = error_type or _bounded_label(error.get("error_type"))
            if status_code is None:
                provider_code = provider_code or _bounded_label(raw_error_code)
        elif error:
            message = str(error)
        elif payload.get("message"):
            message = str(payload["message"])
        status_code = status_code or _http_status(
            payload.get("status") or payload.get("code")
        )
        error_type = error_type or _bounded_label(payload.get("error_type"))
    result = (message or fallback).replace("\x00", "").strip()
    return ProviderErrorDetails(
        message=result[:2_000],
        status_code=status_code,
        error_type=error_type,
        provider_code=provider_code,
    )


def provider_error_message(payload: Any, *, fallback: str) -> str:
    """Backward-compatible message-only view of :func:`provider_error_details`."""

    return provider_error_details(payload, fallback=fallback).message


def _http_status(value: Any) -> int | None:
    try:
        status = int(value)
    except (TypeError, ValueError):
        return None
    return status if 100 <= status <= 599 else None


def _bounded_label(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list, tuple, set)):
        return None
    label = str(value).replace("\x00", "").strip()
    return label[:120] or None


__all__ = [
    "ProviderErrorDetails",
    "ProviderProtocolError",
    "ToolCallAccumulator",
    "json_object",
    "provider_error_details",
    "provider_error_message",
    "to_openai_messages",
    "to_openai_tools",
]
