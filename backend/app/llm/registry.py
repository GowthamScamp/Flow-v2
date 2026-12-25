"""Extensible provider adapter registry and safe built-in profile presets."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

import httpx

from ..settings.models import (
    OLLAMA_DEFAULT_BASE_URL,
    OPENROUTER_DEFAULT_BASE_URL,
    ProviderKind,
    ProviderProfile,
)
from .base import LLMClient
from .errors import ProviderConfigurationError
from .ollama_client import OllamaClient
from .openrouter_client import OpenRouterClient


@dataclass(frozen=True, slots=True)
class ProviderBuildContext:
    profile: ProviderProfile
    api_key: str | None
    http_client: httpx.AsyncClient | None
    max_retries: int | None
    #: Ollama only: how long the model stays loaded, and whether models that
    #: can think do so by default (ADR-036).
    keep_alive: int | str | None = None
    think_by_default: bool = False
    #: OpenRouter only: the task the client is for, to keep it with one provider.
    task_id: str | None = None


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
        keep_alive=context.keep_alive,
        think_by_default=context.think_by_default,
    )


def _openrouter(context: ProviderBuildContext) -> LLMClient:
    assert context.api_key is not None
    profile = context.profile
    assert profile.base_url is not None
    return OpenRouterClient(
        api_key=context.api_key,
        model=profile.model,
        base_url=profile.base_url,
        context_window=profile.context_window,
        default_max_tokens=profile.max_output_tokens,
        temperature=profile.temperature,
        capabilities=profile.capabilities,
        reasoning=profile.reasoning,
        supports_tools=profile.capabilities.tool_calling,
        max_retries=1 if context.max_retries is None else context.max_retries,
        client=context.http_client,
        task_id=context.task_id,
    )


provider_registry = ProviderRegistry()
for _registration in (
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
):
    provider_registry.register(_registration)


#: The two ways to run a model (ADR-035): on this machine, or through one key.
PROVIDER_PRESETS: tuple[ProviderPreset, ...] = (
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
