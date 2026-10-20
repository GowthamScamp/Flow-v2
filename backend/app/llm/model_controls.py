"""Apply selected defaults and known model limits before any network request."""

from __future__ import annotations

from dataclasses import replace

from ..agent.content import DocumentPart, ImagePart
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
    for message in request.messages:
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
    return replace(request, reasoning=reasoning, max_tokens=max_tokens)
