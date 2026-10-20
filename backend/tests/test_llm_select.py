"""Provider selection requires explicit configuration; missing stays unavailable."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Config, load_config
from app.llm.errors import ProviderConfigurationError
from app.llm.ollama_client import OllamaClient
from app.llm.openrouter_client import OpenRouterClient
from app.llm.select import active_backend_name, build_llm_client


def _cfg() -> Config:
    return Config(tavily_api_key=None, workspace_dir=Path("."))


def test_missing_provider_reports_unconfigured():
    with pytest.raises(ProviderConfigurationError, match="provider"):
        build_llm_client(_cfg())
    assert active_backend_name(_cfg()) == "unconfigured"


def test_explicit_ollama_selection_never_falls_back_to_mock():
    missing_model = Config(
        tavily_api_key=None,
        workspace_dir=Path("."),
        llm_provider="ollama",
    )
    with pytest.raises(ProviderConfigurationError) as raised:
        build_llm_client(missing_model)
    assert raised.value.code == "model_missing"

    configured = Config(
        tavily_api_key=None,
        workspace_dir=Path("."),
        llm_provider="ollama",
        ollama_model="qwen3:8b",
    )
    client = build_llm_client(configured)
    assert isinstance(client, OllamaClient)
    asyncio.run(client.aclose())
    assert active_backend_name(configured) == "ollama"


def test_explicit_openrouter_selection_uses_dedicated_client():
    configured = Config(
        tavily_api_key=None,
        workspace_dir=Path("."),
        llm_provider="openrouter",
        openrouter_api_key="sk-or-test",
    )
    client = build_llm_client(configured)
    assert isinstance(client, OpenRouterClient)
    asyncio.run(client.aclose())
    assert active_backend_name(configured) == "openrouter"


@pytest.mark.parametrize("retired", ["vllm", "anthropic", "openai_compatible"])
def test_retired_providers_are_refused_by_name(retired):
    # Ollama and OpenRouter are the two providers (ADR-035); a headless setup
    # still naming another fails at startup, saying which values are valid.
    with pytest.raises(ValidationError):
        Config(llm_provider=retired)
    with pytest.raises(ValueError, match="LLM_PROVIDER"):
        load_config({"LLM_PROVIDER": retired})
