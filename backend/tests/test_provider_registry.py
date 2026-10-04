from __future__ import annotations

import httpx
import pytest

from app.llm.factory import build_provider_client
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.registry import provider_catalog, provider_registry
from app.settings import ACTIVE_PROVIDER_KINDS, ProviderProfile


def test_registry_covers_every_provider_kind():
    assert set(provider_registry.registrations) == set(ACTIVE_PROVIDER_KINDS)
    assert {item["id"] for item in provider_catalog()} == {
        "ollama",
        "openrouter",
        "vllm",
        "anthropic",
        "openai_compatible",
    }


@pytest.mark.asyncio
async def test_vllm_omits_authorization_header_when_no_optional_key_is_configured():
    seen_authorization = "not-called"

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal seen_authorization
        seen_authorization = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"id": "local-model"}]})

    profile = ProviderProfile(
        name="vLLM",
        kind="vllm",
        base_url="http://127.0.0.1:8000/v1",
        model="local-model",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = build_provider_client(profile, http_client=http)
        assert isinstance(client, OpenAICompatibleClient)
        models = await client.list_models()

    assert [model.id for model in models] == ["local-model"]
    assert seen_authorization is None
