from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest
from app.llm.factory import build_provider_client
from app.llm.openrouter_client import OpenRouterClient
from app.llm.provider_service import ProviderRuntimeService
from app.settings import (
    MemorySecretStore,
    ModelInfo,
    ProviderCapabilities,
    ProviderHealth,
    ProviderProfile,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
)


def test_openrouter_profile_uses_official_api_root_and_repairs_models_page_url():
    default = ProviderProfile(
        name="OpenRouter", kind="openrouter", model="openrouter/free"
    )
    repaired = ProviderProfile(
        name="OpenRouter pasted from the website",
        kind="openrouter",
        base_url="https://openrouter.ai/models",
        model="openrouter/free",
    )

    assert default.base_url == "https://openrouter.ai/api/v1"
    assert repaired.base_url == "https://openrouter.ai/api/v1"


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/api/v1",
        "https://openrouter.ai/keys",
        "https://openrouter.ai:8443/api/v1",
        "http://openrouter.ai/api/v1",
    ],
)
def test_openrouter_profile_rejects_non_api_targets(url):
    with pytest.raises(ValidationError):
        ProviderProfile(name="Unsafe", kind="openrouter", base_url=url)


@pytest.mark.asyncio
async def test_openrouter_factory_attributes_and_streams_from_official_endpoint():
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["authorization"] = request.headers.get("authorization")
        seen["title"] = request.headers.get("x-openrouter-title")
        seen["current_title"] = request.headers.get("x-title")
        seen["metadata"] = request.headers.get("x-openrouter-metadata")
        seen["payload"] = json.loads(request.content)
        return httpx.Response(
            200,
            content=(
                "data: "
                '{"choices":[{"delta":{"content":"ready"}'
                ',"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    profile = ProviderProfile(
        name="OpenRouter",
        kind="openrouter",
        model="openrouter/free",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = build_provider_client(profile, api_key="sk-or-test", http_client=http)
        assert isinstance(client, OpenRouterClient)
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert seen == {
        "path": "/api/v1/chat/completions",
        "authorization": "Bearer sk-or-test",
        "title": "Flow",
        "current_title": "Flow",
        "metadata": "enabled",
        "payload": {
            "model": "openrouter/free",
            "messages": [{"role": "user", "content": "hello"}],
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0.2,
            "max_tokens": 4096,
            "provider": {"allow_fallbacks": True, "require_parameters": False},
        },
    }
    assert [event.delta for event in events if event.type == "text_delta"] == ["ready"]
    assert events[-1].result.stop_reason == "end_turn"


@pytest.mark.asyncio
async def test_openrouter_model_discovery_maps_tool_and_context_capabilities():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/models"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "vendor/tool-model",
                        "name": "Tool Model",
                        "context_length": 131072,
                        "supported_parameters": [
                            "tools",
                            "response_format",
                            "reasoning",
                        ],
                        "architecture": {"input_modalities": ["text", "image"]},
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(api_key="key", model="vendor/tool-model", client=http)
        models = await client.list_models()

    assert models[0].id == "vendor/tool-model"
    assert models[0].name == "Tool Model"
    assert models[0].context_window == 131072
    assert models[0].capabilities.tool_calling is True
    assert models[0].capabilities.vision is True
    assert models[0].capabilities.json_mode is True
    assert models[0].capabilities.reasoning is True


@pytest.mark.asyncio
async def test_openrouter_retries_typed_http_provider_failure_with_actionable_message(
    monkeypatch,
):
    calls = 0
    delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    monkeypatch.setattr("app.llm.openai_compatible_client.asyncio.sleep", fake_sleep)

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                500,
                headers={"Retry-After": "7"},
                json={
                    "error": {
                        "code": 500,
                        "message": "Provider returned error",
                        "metadata": {"error_type": "server"},
                    }
                },
            )
        return httpx.Response(
            200,
            content=(
                "data: "
                '{"choices":[{"delta":{"content":"ok"},"f'
                'inish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="sk-or-test-key",
            model="vendor/free-model:free",
            client=http,
            max_retries=1,
            base_backoff=0.0,
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert calls == 2
    assert [event.type for event in events] == ["retry", "text_delta", "done"]
    assert events[0].delay_s == 7.0
    assert delays == [7.0]
    assert "temporarily unable" in events[0].reason
    assert "API key was accepted" in events[0].reason
    assert "Provider returned error" not in events[0].reason


@pytest.mark.asyncio
async def test_openrouter_retries_typed_midstream_error_before_content():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            error = {
                "error": {
                    "code": 503,
                    "message": "Provider returned error",
                    "metadata": {"error_type": "provider_overloaded"},
                },
                "choices": [{"delta": {"content": ""}, "finish_reason": "error"}],
            }
            return httpx.Response(200, content=f"data: {json.dumps(error)}\n\n")
        return httpx.Response(
            200,
            content=(
                "data: "
                '{"choices":[{"delta":{"content":"ready"}'
                ',"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="key",
            model="vendor/model",
            client=http,
            max_retries=1,
            base_backoff=0.0,
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert calls == 2
    assert events[0].type == "retry"
    assert "provider_overloaded" in events[0].reason
    assert events[-1].result.stop_reason == "end_turn"


@pytest.mark.asyncio
async def test_openrouter_authentication_error_is_not_retried_and_is_actionable():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            401,
            json={"error": {"code": 401, "message": "Unauthorized"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="secret-key",
            model="vendor/model",
            client=http,
            max_retries=3,
            base_backoff=0.0,
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert calls == 1
    assert [event.type for event in events] == ["done"]
    assert "rejected the API key" in events[0].result.error
    assert "secret-key" not in events[0].result.error


@pytest.mark.asyncio
async def test_openrouter_probe_verifies_streaming_and_requires_tool_parameters():
    seen_payload: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_payload.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=(
                "data: "
                '{"choices":[{"delta":{"content":"OK"},"f'
                'inish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(api_key="key", model="vendor/model", client=http)
        await client.probe_chat()

    assert seen_payload["max_tokens"] == 32
    assert seen_payload["provider"] == {
        "allow_fallbacks": True,
        "require_parameters": True,
    }
    tools = seen_payload["tools"]
    assert isinstance(tools, list)
    assert tools[0]["function"]["name"] == "flow_health_check"


async def _probe_payload(capabilities: ProviderCapabilities) -> dict[str, object]:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=(
                'data: {"choices":[{"delta":{"content":"OK"},"finish_reason":"stop"}]}'
                "\n\ndata: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="key",
            model="anthropic/claude-sonnet-5.5",
            client=http,
            capabilities=capabilities,
        )
        await client.probe_chat()
    return seen


@pytest.mark.asyncio
async def test_openrouter_omits_parameters_the_model_does_not_take():
    """Claude 5.x on OpenRouter lists no `temperature`.

    With tools present the request requires every parameter it sends, so a
    temperature made OpenRouter find no endpoint and answer 404 for a model it
    serves: every coding and research request failed, and so did the health
    check.
    """

    payload = await _probe_payload(
        ProviderCapabilities(
            tool_calling=True,
            raw={"tools", "tool_choice", "max_tokens", "reasoning", "stop"},
        )
    )
    assert "temperature" not in payload
    assert payload["tools"]
    assert payload["provider"] == {"allow_fallbacks": True, "require_parameters": True}


@pytest.mark.asyncio
async def test_openrouter_explains_a_model_with_no_matching_endpoint():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            404,
            json={
                "error": {
                    "code": 404,
                    "message": (
                        "No endpoints found that can handle the requested parameters."
                    ),
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(api_key="key", model="vendor/model", client=http)
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    error = events[-1].result.error or ""
    assert "no endpoint for model 'vendor/model'" in error
    assert "can handle the requested parameters" in error
    assert "could not find" not in error


@pytest.mark.asyncio
async def test_openrouter_keeps_temperature_when_the_model_takes_it_or_is_unknown():
    listed = await _probe_payload(
        ProviderCapabilities(raw={"tools", "temperature", "max_tokens"})
    )
    unknown = await _probe_payload(ProviderCapabilities())
    assert listed["temperature"] == 0.0
    assert unknown["temperature"] == 0.0


@pytest.mark.asyncio
async def test_openrouter_settings_health_runs_inference_probe(tmp_path, monkeypatch):
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    created = service.create_provider(
        ProviderProfileCreate(
            id="openrouter",
            name="OpenRouter",
            kind="openrouter",
            model="vendor/tool-model",
            api_key="sk-or-test-key",
        )
    )
    probes = 0

    class FakeOpenRouterClient:
        async def list_models(self):
            return [
                ModelInfo(
                    id="vendor/tool-model",
                    name="Tool Model",
                    capabilities=ProviderCapabilities(tool_calling=True),
                )
            ]

        async def probe_chat(self):
            nonlocal probes
            probes += 1

        async def aclose(self):
            return None

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client",
        lambda *args, **kwargs: FakeOpenRouterClient(),
    )

    result = await ProviderRuntimeService(service).test_provider(created.id)

    assert result.ok is True
    assert probes == 1
    assert "streamed inference and tool schemas verified" in result.message
    saved = service.get_provider_profile(created.id)
    assert saved.last_health is ProviderHealth.HEALTHY
    assert saved.capabilities.tool_calling is True


@pytest.mark.asyncio
async def test_verify_credentials_calls_the_authenticated_key_endpoint():
    """/models is unauthenticated, so only /key can prove the key is good."""

    seen: dict[str, str] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"data": {"label": "test", "usage": 0}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="sk-real", model="", client=http, max_retries=0
        )
        await client.verify_credentials()

    assert seen["path"] == "/api/v1/key"
    assert seen["auth"] == "Bearer sk-real"


@pytest.mark.asyncio
async def test_verify_credentials_rejects_a_bad_key_and_hides_it():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"message": "No auth credentials found"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(
            api_key="sk-secret-value", model="", client=http, max_retries=0
        )
        with pytest.raises(Exception) as raised:
            await client.verify_credentials()

    message = str(raised.value)
    assert "rejected the API key" in message
    assert "sk-secret-value" not in message
