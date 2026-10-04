"""Extensible provider adapter registry and safe built-in profile presets."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

import httpx

from ..settings.models import (
    ANTHROPIC_DEFAULT_BASE_URL,
    OLLAMA_DEFAULT_BASE_URL,
    OPENAI_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_BASE_URL,
    VLLM_DEFAULT_BASE_URL,
    ProviderKind,
    ProviderProfile,
)
from .anthropic_client import AnthropicClient
from .base import LLMClient
from .errors import ProviderConfigurationError
from .ollama_client import OllamaClient
from .openai_compatible_client import OpenAICompatibleClient
from .openrouter_client import OpenRouterClient


@dataclass(frozen=True, slots=True)
class ProviderBuildContext:
    profile: ProviderProfile
    api_key: str | None
    http_client: httpx.AsyncClient | None
    max_retries: int | None


ProviderBuilder = Callable[[ProviderBuildContext], LLMClient]


@dataclass(frozen=True, slots=True)
class ProviderRegistration:
    kind: ProviderKind
    label: str
    default_base_url: str
    requires_api_key: bool
    local: bool
    builder: ProviderBuilder


@dataclass(frozen=True, slots=True)
class ProviderPreset:
    id: str
    label: str
    kind: ProviderKind
    base_url: str
    model: str = ""
    description: str = ""
    recommended: bool = False


class ProviderRegistry:
    """Maps stable provider kinds to adapters without branching at call sites."""

    def __init__(self) -> None:
        self._registrations: dict[ProviderKind, ProviderRegistration] = {}

    def register(self, registration: ProviderRegistration) -> None:
        if registration.kind in self._registrations:
            raise ValueError(
                f"provider kind '{registration.kind.value}' is already registered"
            )
        self._registrations[registration.kind] = registration

    def get(self, kind: ProviderKind | str) -> ProviderRegistration:
        try:
            normalized = ProviderKind(kind)
            return self._registrations[normalized]
        except (ValueError, KeyError) as exc:
            raise ProviderConfigurationError(
                f"Unsupported provider kind: {kind}",
                code="provider_kind_unsupported",
            ) from exc

    @property
    def registrations(self) -> Mapping[ProviderKind, ProviderRegistration]:
        return MappingProxyType(self._registrations)


def _ollama(context: ProviderBuildContext) -> LLMClient:
    profile = context.profile
    assert profile.base_url is not None
    return OllamaClient(
        model=profile.model,
        base_url=profile.base_url,
        context_window=profile.context_window,
        default_max_tokens=profile.max_output_tokens,
        temperature=profile.temperature,
        capabilities=profile.capabilities,
        reasoning=profile.reasoning,
        supports_tools=profile.capabilities.tool_calling,
        # Ollama returns thinking in its own field, but only when the request
        # asks for it -- and rejects the flag on models that cannot reason, so
        # it is sent only once /api/show has reported the capability.
        supports_reasoning=profile.capabilities.reasoning,
        max_retries=1 if context.max_retries is None else context.max_retries,
        client=context.http_client,
    )


def _openai_compatible(context: ProviderBuildContext) -> LLMClient:
    profile = context.profile
    assert profile.base_url is not None
    return OpenAICompatibleClient(
        api_key=context.api_key,
        model=profile.model,
        base_url=profile.base_url,
        default_max_tokens=profile.max_output_tokens,
        temperature=profile.temperature,
        capabilities=profile.capabilities,
        reasoning=profile.reasoning,
        supports_tools=profile.capabilities.tool_calling,
        max_retries=1 if context.max_retries is None else context.max_retries,
        client=context.http_client,
        provider_kind=profile.kind,
        provider_name=profile.name,
    )


def _openrouter(context: ProviderBuildContext) -> LLMClient:
    assert context.api_key is not None
    profile = context.profile
    assert profile.base_url is not None
    return OpenRouterClient(
        api_key=context.api_key,
        model=profile.model,
        base_url=profile.base_url,
        default_max_tokens=profile.max_output_tokens,
        temperature=profile.temperature,
        capabilities=profile.capabilities,
        reasoning=profile.reasoning,
        supports_tools=profile.capabilities.tool_calling,
        max_retries=1 if context.max_retries is None else context.max_retries,
        client=context.http_client,
    )


def _anthropic(context: ProviderBuildContext) -> LLMClient:
    assert context.api_key is not None
    profile = context.profile
    assert profile.base_url is not None
    return AnthropicClient(
        api_key=context.api_key,
        model=profile.model,
        base_url=profile.base_url,
        default_max_tokens=profile.max_output_tokens,
        temperature=profile.temperature,
        capabilities=profile.capabilities,
        reasoning=profile.reasoning,
        max_retries=1 if context.max_retries is None else context.max_retries,
        client=context.http_client,
    )


provider_registry = ProviderRegistry()
for _registration in (
    ProviderRegistration(
        ProviderKind.OPENAI_COMPATIBLE,
        "OpenAI-compatible",
        OPENAI_DEFAULT_BASE_URL,
        False,
        False,
        _openai_compatible,
    ),
    ProviderRegistration(
        ProviderKind.ANTHROPIC,
        "Anthropic",
        ANTHROPIC_DEFAULT_BASE_URL,
        True,
        False,
        _anthropic,
    ),
    ProviderRegistration(
        ProviderKind.OLLAMA,
        "Ollama",
        OLLAMA_DEFAULT_BASE_URL,
        False,
        True,
        _ollama,
    ),
    ProviderRegistration(
        ProviderKind.OPENROUTER,
        "OpenRouter",
        OPENROUTER_DEFAULT_BASE_URL,
        True,
        False,
        _openrouter,
    ),
    ProviderRegistration(
        ProviderKind.VLLM,
        "vLLM",
        VLLM_DEFAULT_BASE_URL,
        False,
        True,
        _openai_compatible,
    ),
):
    provider_registry.register(_registration)


PROVIDER_PRESETS: tuple[ProviderPreset, ...] = (
    ProviderPreset(
        "openai_compatible",
        "OpenAI-compatible",
        ProviderKind.OPENAI_COMPATIBLE,
        OPENAI_DEFAULT_BASE_URL,
        description="OpenAI, LM Studio or a custom compatible endpoint.",
    ),
    ProviderPreset(
        "anthropic",
        "Anthropic",
        ProviderKind.ANTHROPIC,
        ANTHROPIC_DEFAULT_BASE_URL,
        description="Claude with native thinking and document inputs.",
    ),
    ProviderPreset(
        "ollama",
        "Local Ollama",
        ProviderKind.OLLAMA,
        OLLAMA_DEFAULT_BASE_URL,
        description="Private local inference with native Ollama model management.",
    ),
    ProviderPreset(
        "openrouter",
        "OpenRouter",
        ProviderKind.OPENROUTER,
        OPENROUTER_DEFAULT_BASE_URL,
        "openrouter/free",
        "One API key for a broad model catalog.",
        True,
    ),
    ProviderPreset(
        "vllm",
        "vLLM",
        ProviderKind.VLLM,
        VLLM_DEFAULT_BASE_URL,
        description="Managed local safetensors model or external vLLM server.",
    ),
)


def provider_catalog() -> list[dict[str, object]]:
    """Return API-safe adapter metadata and first-party setup presets."""

    return [
        {
            "id": preset.id,
            "label": preset.label,
            "kind": preset.kind.value,
            "base_url": preset.base_url,
            "model": preset.model,
            "description": preset.description,
            "recommended": preset.recommended,
            "requires_api_key": provider_registry.get(preset.kind).requires_api_key,
            "local": provider_registry.get(preset.kind).local,
        }
        for preset in PROVIDER_PRESETS
    ]


__all__ = [
    "PROVIDER_PRESETS",
    "ProviderBuildContext",
    "ProviderPreset",
    "ProviderRegistration",
    "ProviderRegistry",
    "provider_catalog",
    "provider_registry",
]
