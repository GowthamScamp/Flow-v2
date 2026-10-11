from __future__ import annotations

import json

import httpx
import pytest

from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest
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


@pytest.mark.asyncio
async def test_ollama_reserves_only_the_context_a_request_can_use():
    """B-058: discovery stores the model's maximum (262k for qwen3.5), and
    Ollama reserves memory for the whole window it is sent -- 6.8 GB for a 2B
    model -- though the conversation budget never fills more than its limit."""

    seen_options: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_options.update(json.loads(request.content)["options"])
        done = {"message": {"role": "assistant", "content": "ok"}, "done": True}
        return httpx.Response(200, content=json.dumps(done))

    profile = ProviderProfile(
        name="Ollama",
        kind="ollama",
        base_url="http://127.0.0.1:11434",
        model="qwen3.5:2b",
        context_window=262_144,
    )
    request = CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        limited = build_provider_client(profile, http_client=http, context_limit=32_768)
        [_ async for _ in limited.stream(request)]
        assert seen_options["num_ctx"] == 32_768
        # A limit above the model's own window never raises it.
        roomy = build_provider_client(profile, http_client=http, context_limit=10**6)
        [_ async for _ in roomy.stream(request)]
        assert seen_options["num_ctx"] == 262_144
