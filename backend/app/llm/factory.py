"""Build real LLM adapters from persisted provider profiles."""

from __future__ import annotations

import httpx

from ..settings.models import ProviderProfile
from ..settings.secrets import SecretStore
from .base import LLMClient
from .errors import ProviderConfigurationError
from .registry import ProviderBuildContext, provider_registry


def build_provider_client(
    profile: ProviderProfile,
    *,
    secrets: SecretStore | None = None,
    api_key: str | None = None,
    http_client: httpx.AsyncClient | None = None,
    require_model: bool = True,
    max_retries: int | None = None,
    context_limit: int | None = None,
) -> LLMClient:
    """Return the selected real adapter or raise a stable configuration error.

    Unlike the legacy environment auto-selector, this function never falls back
    to a mock: choosing a production profile is an explicit user decision.

    ``context_limit`` is the most context a request can hold (the conversation
    budget). Local servers such as Ollama reserve memory for the whole window
    they are given, so the profile's window -- often the model's maximum, from
    discovery -- is narrowed to it.
    """

    if not profile.enabled or profile.archived:
        raise ProviderConfigurationError(
            f"Provider profile '{profile.name}' is disabled.", code="provider_disabled"
        )
    if require_model and not profile.model.strip():
        raise ProviderConfigurationError(
            f"Provider profile '{profile.name}' has no selected model.",
            code="model_missing",
        )

    registration = provider_registry.get(profile.kind)
    if context_limit is not None and profile.context_window > context_limit:
        profile = profile.model_copy(update={"context_window": context_limit})

    resolved_key = api_key
    if resolved_key is None and profile.secret_ref and secrets is not None:
        resolved_key = secrets.get(profile.secret_ref)
    if registration.requires_api_key and not resolved_key:
        raise ProviderConfigurationError(
            f"Provider profile '{profile.name}' has no available API key.",
            code="provider_secret_missing",
        )
    return registration.builder(
        ProviderBuildContext(
            profile=profile,
            api_key=resolved_key,
            http_client=http_client,
            max_retries=max_retries,
        )
    )


__all__ = ["build_provider_client"]
