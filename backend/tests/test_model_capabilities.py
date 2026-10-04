"""Model metadata follows endpoint/model identity and gates requests offline."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import httpx
import pytest

from app.agent.content import DocumentPart, ImagePart
from app.agent.events import ChatMessage
from app.llm.anthropic_client import AnthropicClient
from app.llm.base import CompletionRequest, ReasoningOptions, StreamDone
from app.llm.factory import build_provider_client
from app.llm.openrouter_client import OpenRouterClient
from app.llm.provider_service import ProviderRuntimeService
from app.settings import (
    MemorySecretStore,
    ModelInfo,
    ProviderCapabilities,
    ProviderProfileCreate,
    ProviderProfileUpdate,
    SettingsService,
    SettingsStore,
)


def service(tmp_path):
    return SettingsService(SettingsStore(tmp_path / "settings.db"), MemorySecretStore())


@pytest.mark.asyncio
async def test_discovery_persists_limits_and_restores_each_model(tmp_path, monkeypatch):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="custom", name="Custom", kind="openai_compatible", model="one"
        )
    )

    class Client:
        async def list_models(self):
            return [
                ModelInfo(
                    id="one",
                    name="One",
                    context_window=128_000,
                    max_output_tokens=2048,
                    capabilities=ProviderCapabilities(tool_calling=False),
                ),
                ModelInfo(
                    id="two",
                    name="Two",
                    context_window=64_000,
                    capabilities=ProviderCapabilities(tool_calling=True),
                ),
            ]

        async def aclose(self):
            pass

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client", lambda *a, **k: Client()
    )
    await ProviderRuntimeService(settings).list_models("custom")
    first = settings.get_provider_profile("custom")
    assert first.context_window == 128_000
    assert first.max_output_tokens == 2048
    assert first.capabilities.tool_calling is False
    settings.update_provider("custom", ProviderProfileUpdate(model="two"))
    assert settings.get_provider_profile("custom").capabilities.tool_calling is True
    settings.update_provider("custom", ProviderProfileUpdate(model="one"))
    assert settings.get_provider_profile("custom").context_window == 128_000
    reopened = service(tmp_path)
    assert reopened.get_provider_profile("custom").capabilities.tool_calling is False
    settings.update_provider(
        "custom", ProviderProfileUpdate(base_url="https://example.org/v1")
    )
    assert settings.get_provider_profile("custom").capabilities.tool_calling is None


def test_v10_upgrade_is_backed_up_and_preserves_profiles(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(ProviderProfileCreate(id="kept", name="Kept", kind="vllm"))
    with closing(sqlite3.connect(settings.store.path)) as conn, conn:
        conn.execute("PRAGMA user_version = 10")
    reopened = service(tmp_path)
    assert reopened.store.schema_version == 11
    assert reopened.get_provider_profile("kept").id == "kept"
    assert len(list((tmp_path / "backups").glob("settings-v10-*.db"))) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["anthropic", "openrouter", "openai_compatible", "ollama"]
)
async def test_known_unsupported_reasoning_never_contacts_provider(tmp_path, kind):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind=kind,
            model="model",
            api_key="fixture-key",
            capabilities=ProviderCapabilities(reasoning=False),
        )
        if kind != "ollama"
        else ProviderProfileCreate(
            id="p",
            name="Provider",
            kind=kind,
            model="model",
            capabilities=ProviderCapabilities(reasoning=False),
        )
    )
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = build_provider_client(
            settings.get_provider_profile("p"),
            secrets=settings.secrets,
            http_client=transport,
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(
                    messages=[ChatMessage(role="user", content="hello")],
                    reasoning=ReasoningOptions(effort="high"),
                )
            )
        ]
    assert not calls
    assert isinstance(events[-1], StreamDone)
    assert events[-1].result.stop_reason == "error"


@pytest.mark.asyncio
async def test_ollama_discovers_named_thinking_controls(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(id="o", name="Ollama", kind="ollama", model="m")
    )
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "capabilities": ["completion", "thinking"],
                "thinking": {"values": ["low", "medium", "high"], "default": "medium"},
                "model_info": {
                    "general.architecture": "gptoss",
                    "gptoss.context_length": 131072,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = build_provider_client(
            settings.get_provider_profile("o"), http_client=transport
        )
        model = await client.show_model("m")
    assert model.capabilities.reasoning_efforts == ["low", "medium", "high"]
    assert model.context_window == 131072


def test_reasoning_preferences_round_trip_and_reset_on_model_change(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind="vllm",
            model="one",
            capabilities=ProviderCapabilities(
                reasoning=True, reasoning_efforts=["high"]
            ),
            reasoning=ReasoningOptions(effort="high"),
        )
    )
    assert service(tmp_path).get_provider_profile("p").reasoning.effort == "high"
    settings.update_provider("p", ProviderProfileUpdate(model="unknown"))
    assert settings.get_provider_profile("p").reasoning is None


@pytest.mark.asyncio
async def test_native_model_catalogs_expose_pdf_thinking_and_limits():
    def handler(request):
        if request.url.host == "api.anthropic.com":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "claude",
                            "max_input_tokens": 200000,
                            "max_tokens": 8192,
                            "capabilities": {
                                "image_input": {"supported": True},
                                "pdf_input": {"supported": True},
                                "thinking": {
                                    "supported": True,
                                    "types": {"enabled": {"supported": False}},
                                },
                                "effort": {
                                    "supported": True,
                                    "high": {"supported": True},
                                    "max": {"supported": True},
                                    "low": {"supported": False},
                                },
                            },
                        }
                    ],
                    "has_more": False,
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "openrouter/model",
                        "context_length": 131072,
                        "supported_parameters": ["tools", "reasoning_effort"],
                        "reasoning": {
                            "supported_efforts": ["high", "max"],
                            "mandatory": True,
                            "supports_max_tokens": False,
                        },
                        "architecture": {"input_modalities": ["text", "image", "file"]},
                        "top_provider": {"max_completion_tokens": 4096},
                        "pricing": {"prompt": "0.000002", "completion": "0.000006"},
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        a = (
            await AnthropicClient(
                api_key="fixture", model="claude", client=transport
            ).list_models()
        )[0]
        o = (
            await OpenRouterClient(
                api_key="fixture", model="m", client=transport
            ).list_models()
        )[0]
    assert a.capabilities.pdf is True
    assert a.capabilities.reasoning_efforts == ["high", "max"]
    assert a.capabilities.thinking_budget is False
    assert a.max_output_tokens == 8192
    assert o.capabilities.pdf is True
    assert o.capabilities.reasoning_efforts == ["high", "max"]
    assert o.capabilities.reasoning_mandatory is True
    assert o.max_output_tokens == 4096
    assert o.pricing["prompt"] == "0.000002"


@pytest.mark.asyncio
async def test_discovery_cannot_overwrite_a_newer_endpoint(tmp_path, monkeypatch):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p", name="Provider", kind="openai_compatible", model="m"
        )
    )

    class Client:
        async def list_models(self):
            settings.update_provider(
                "p", ProviderProfileUpdate(base_url="https://example.com/v1")
            )
            return [ModelInfo(id="m", name="M", context_window=200000)]

        async def aclose(self):
            pass

    monkeypatch.setattr(
        "app.llm.provider_service.build_provider_client", lambda *a, **k: Client()
    )
    await ProviderRuntimeService(settings).list_models("p")
    assert settings.get_provider_profile("p").context_window == 32768


@pytest.mark.asyncio
async def test_selected_reasoning_and_output_limit_reach_real_adapter(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind="openai_compatible",
            model="m",
            capabilities=ProviderCapabilities(
                reasoning=True, reasoning_efforts=["high"], max_output_tokens=1024
            ),
            reasoning=ReasoningOptions(effort="high"),
        )
    )
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            text='data: {"choices":[{"delta":{"content":"ok"},'
            '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n',
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = build_provider_client(
            settings.get_provider_profile("p"), http_client=transport
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(
                    messages=[ChatMessage(role="user", content="hello")],
                    max_tokens=4096,
                )
            )
        ]
    assert events[-1].result.stop_reason == "end_turn"
    assert bodies[0]["reasoning_effort"] == "high"
    assert bodies[0]["max_completion_tokens"] == 1024


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "part",
    [
        ImagePart(media_type="image/png", data="aW1hZ2U="),
        DocumentPart(media_type="application/pdf", data="cGRm"),
    ],
)
async def test_known_unsupported_inputs_are_rejected_without_network(tmp_path, part):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind="anthropic",
            model="m",
            api_key="fixture",
            capabilities=ProviderCapabilities(vision=False, pdf=False),
        )
    )
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = build_provider_client(
            settings.get_provider_profile("p"),
            secrets=settings.secrets,
            http_client=transport,
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content=[part])])
            )
        ]
    assert calls == []
    assert events[-1].result.error_code == "provider_configuration_error"


def test_metadata_can_revoke_old_reasoning_preferences(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind="vllm",
            model="m",
            capabilities=ProviderCapabilities(
                reasoning=True, reasoning_efforts=["high"]
            ),
            reasoning=ReasoningOptions(effort="high"),
        )
    )
    settings.record_model_metadata(
        "p",
        "http://127.0.0.1:8000/v1",
        [
            ModelInfo(
                id="m", name="M", capabilities=ProviderCapabilities(reasoning=False)
            )
        ],
    )
    assert settings.get_provider_profile("p").reasoning is None
    assert settings.get_provider_profile("p").capabilities.reasoning is False


def test_model_change_can_clear_reasoning_and_capabilities_together(tmp_path):
    settings = service(tmp_path)
    settings.create_provider(
        ProviderProfileCreate(
            id="p",
            name="Provider",
            kind="vllm",
            model="thinking",
            capabilities=ProviderCapabilities(
                reasoning=True, reasoning_efforts=["high"]
            ),
            reasoning=ReasoningOptions(effort="high"),
        )
    )
    settings.update_provider(
        "p",
        ProviderProfileUpdate(
            model="text",
            reasoning=None,
            capabilities=ProviderCapabilities(reasoning=False),
        ),
    )
    assert settings.get_provider_profile("p").reasoning is None


@pytest.mark.parametrize("value", [True, 0, -1, 1.5, "100000", 10**12])
@pytest.mark.asyncio
async def test_malformed_discovered_limits_stay_unknown(value):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "m",
                        "context_length": value,
                        "top_provider": {"max_completion_tokens": value},
                        "pricing": {"prompt": "NaN", "completion": "-1", "image": "0"},
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        model = (
            await OpenRouterClient(
                api_key="fixture", model="m", client=transport
            ).list_models()
        )[0]
    assert model.context_window is None
    assert model.max_output_tokens is None
    assert model.pricing == {"image": "0"}
