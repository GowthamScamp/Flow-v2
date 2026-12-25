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
from .controls import ReasoningEffort, ReasoningOptions
from .errors import ProviderConfigurationError
from .model_metadata import EFFORTS, THINKS_WHEN_ASKED

#: Output tokens kept for thinking, on top of a call's own limit, by effort.
#: Providers that turn an effort into a share of the whole limit (OpenRouter
#: gives Anthropic's models 20% of it for low, 80% for high and 95% for xhigh)
#: must still leave a short answer its own few hundred.
_THINKING_ROOM: dict[ReasoningEffort | None, int] = {
    "medium": 8_000,
    "high": 16_000,
    "xhigh": 32_000,
    "max": 32_000,
}
LEAST_THINKING_ROOM = 4_000


def thinking_for(
    capabilities: ProviderCapabilities, chosen: ReasoningOptions | None
) -> tuple[ReasoningOptions | None, int]:
    """The reasoning of a call with a small limit, and the tokens to add to it.

    Thinking counts against the output limit, so a model that thinks before
    each answer spent all of a small one and wrote nothing. ``chosen`` is what
    the user asked for; without it such a call takes the lowest effort the
    model supports. A model that cannot think is asked as before, and so is one
    that thinks only when asked: naming any effort would switch it on.
    """

    if not (capabilities.reasoning or capabilities.reasoning_mandatory):
        return chosen, 0
    if chosen is None and THINKS_WHEN_ASKED in capabilities.raw:
        return None, 0
    if chosen is None:
        efforts = capabilities.reasoning_efforts
        lowest = min(efforts, key=EFFORTS.index) if efforts else None
        if efforts is None:
            # Not reported: "low" is the one every thinking model has.
            lowest = "low"
        chosen = ReasoningOptions(effort=lowest) if lowest is not None else None
    if chosen is not None and chosen.thinking_budget is not None:
        return chosen, chosen.thinking_budget
    effort = chosen.effort if chosen is not None else None
    return chosen, _THINKING_ROOM.get(effort, LEAST_THINKING_ROOM)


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
