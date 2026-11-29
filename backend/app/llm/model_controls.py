"""Apply selected defaults and known model limits before any network request."""

from __future__ import annotations

from dataclasses import replace

from ..agent.content import (
    TOOL_IMAGE_NOTE,
    ContentPart,
    DocumentPart,
    ImagePart,
    TextPart,
)
from ..agent.events import ChatMessage
from ..settings.models import ProviderCapabilities
from .base import CompletionRequest
from .controls import ReasoningOptions
from .errors import ProviderConfigurationError


def prepare_request(
    request: CompletionRequest,
    capabilities: ProviderCapabilities,
    defaults: ReasoningOptions | None,
    default_max_tokens: int,
) -> CompletionRequest:
    reasoning = request.reasoning if request.reasoning is not None else defaults
    if (
        request.tools
        and request.tool_choice != "none"
        and capabilities.tool_calling is False
    ):
        raise ProviderConfigurationError("This model does not support tool calling.")
    try:
        capabilities.validate_reasoning(reasoning)
    except ValueError as exc:
        # The one control the connection test can trip (a saved reasoning
        # effort the model lacks); named so its remediation hint stays wired.
        raise ProviderConfigurationError(
            str(exc), code="provider_configuration_error"
        ) from exc
    messages = request.messages
    if capabilities.vision is False:
        messages = tool_images_as_text(messages)
    for message in messages:
        if not isinstance(message.content, list):
            continue
        for part in message.content:
            if isinstance(part, ImagePart) and capabilities.vision is False:
                raise ProviderConfigurationError(
                    "This model does not support image input."
                )
            if isinstance(part, DocumentPart) and capabilities.pdf is False:
                raise ProviderConfigurationError(
                    "This model does not support PDF input."
                )
    max_tokens = request.max_tokens or default_max_tokens
    if capabilities.max_output_tokens is not None:
        max_tokens = min(max_tokens, capabilities.max_output_tokens)
    return replace(
        request, messages=messages, reasoning=reasoning, max_tokens=max_tokens
    )


def tool_images_as_text(messages: list[ChatMessage]) -> list[ChatMessage]:
    """The messages with every image in a tool's result replaced by a note.

    For a model known to be text-only. An image the user attached still fails
    the request, so they learn this model cannot see it; a screenshot a tool
    took is the agent's own, and the turn goes on without its pixels. The
    attachment resolver writes the same kind of note when it knows the model
    is text-only; this catches the case where only the client knows (a local
    model whose abilities were read after the conversation began).

    The list is returned unchanged, the same object, when there is nothing to
    replace, and the messages given are never modified.
    """

    if not any(_tool_with_images(message) for message in messages):
        return messages
    out: list[ChatMessage] = []
    for message in messages:
        if not _tool_with_images(message) or not isinstance(message.content, list):
            out.append(message)
            continue
        content: list[ContentPart] = [
            TextPart(text=TOOL_IMAGE_NOTE) if isinstance(part, ImagePart) else part
            for part in message.content
        ]
        out.append(replace(message, content=content))
    return out


def _tool_with_images(message: ChatMessage) -> bool:
    return (
        message.role == "tool"
        and isinstance(message.content, list)
        and any(isinstance(part, ImagePart) for part in message.content)
    )
