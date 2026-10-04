"""Headless development selection for explicitly supported provider kinds."""

from __future__ import annotations

from ..config import Config
from ..config import config as default_config
from .base import LLMClient
from .errors import ProviderConfigurationError
from .factory import build_provider_client


def build_llm_client(cfg: Config | None = None) -> LLMClient:
    """Build from explicitly selected environment configuration.

    Missing configuration remains unavailable; tests/demos inject their own
    scripted clients. Configuration errors never select a fake model.
    Persisted profiles use :func:`build_provider_client`.
    """

    cfg = cfg or default_config
    selected = (cfg.llm_provider or "").strip().lower()
    if selected:
        if selected == "openai_compatible":
            if not cfg.openai_model:
                raise ProviderConfigurationError(
                    "OPENAI_MODEL is required when LLM_PROVIDER=openai_compatible",
                    code="model_missing",
                )
            from .openai_compatible_client import OpenAICompatibleClient

            return OpenAICompatibleClient(
                api_key=cfg.openai_api_key,
                model=cfg.openai_model,
                base_url=cfg.openai_base_url,
                temperature=cfg.llm_temperature,
            )
        if selected == "anthropic":
            if not cfg.anthropic_api_key:
                raise ProviderConfigurationError(
                    "ANTHROPIC_API_KEY is required when LLM_PROVIDER=anthropic",
                    code="provider_secret_missing",
                )
            if not cfg.anthropic_model:
                raise ProviderConfigurationError(
                    "ANTHROPIC_MODEL is required when LLM_PROVIDER=anthropic",
                    code="model_missing",
                )
            from .anthropic_client import AnthropicClient

            return AnthropicClient(
                api_key=cfg.anthropic_api_key,
                model=cfg.anthropic_model,
                base_url=cfg.anthropic_base_url,
                temperature=cfg.llm_temperature,
            )
        if selected == "ollama":
            if not cfg.ollama_model:
                raise ProviderConfigurationError(
                    "OLLAMA_MODEL is required when LLM_PROVIDER=ollama",
                    code="model_missing",
                )
            from .ollama_client import OllamaClient

            return OllamaClient(
                model=cfg.ollama_model,
                base_url=cfg.ollama_base_url,
                temperature=cfg.llm_temperature,
            )
        if selected == "vllm":
            if not cfg.vllm_model:
                raise ProviderConfigurationError(
                    "VLLM_MODEL is required when LLM_PROVIDER=vllm",
                    code="model_missing",
                )
            from ..settings.models import ProviderKind
            from .openai_compatible_client import OpenAICompatibleClient

            return OpenAICompatibleClient(
                api_key=cfg.vllm_api_key,
                model=cfg.vllm_model,
                base_url=cfg.vllm_base_url,
                temperature=cfg.llm_temperature,
                provider_kind=ProviderKind.VLLM,
                provider_name="vLLM",
            )
        if selected == "openrouter":
            if not cfg.openrouter_api_key:
                raise ProviderConfigurationError(
                    "OPENROUTER_API_KEY is required when LLM_PROVIDER=openrouter",
                    code="provider_secret_missing",
                )
            if not cfg.openrouter_model:
                raise ProviderConfigurationError(
                    "OPENROUTER_MODEL is required when LLM_PROVIDER=openrouter",
                    code="model_missing",
                )
            from .openrouter_client import OpenRouterClient

            return OpenRouterClient(
                api_key=cfg.openrouter_api_key,
                model=cfg.openrouter_model,
                base_url=cfg.openrouter_base_url,
                temperature=cfg.llm_temperature,
            )
        raise ProviderConfigurationError(
            f"Unsupported LLM_PROVIDER '{cfg.llm_provider}'",
            code="provider_kind_invalid",
        )

    raise ProviderConfigurationError(
        "No headless provider is configured. "
        "Set LLM_PROVIDER and its model/credentials; "
        "desktop users select a provider in Settings."
    )


def active_backend_name(cfg: Config | None = None) -> str:
    """Provider label for health/bootstrap displays."""

    cfg = cfg or default_config
    selected = (cfg.llm_provider or "").strip().lower()
    return selected or "unconfigured"


__all__ = ["active_backend_name", "build_llm_client", "build_provider_client"]
