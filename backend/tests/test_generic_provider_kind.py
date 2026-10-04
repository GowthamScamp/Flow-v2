"""Generic endpoints reuse the existing adapter without widening archived profiles."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from app.agent.events import ChatMessage
from app.config import Config, load_config
from app.llm.base import CompletionRequest
from app.llm.errors import ProviderConfigurationError
from app.llm.factory import build_provider_client
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.select import build_llm_client
from app.settings import (
    MemorySecretStore,
    ProviderProfile,
    ProviderProfileCreate,
    SettingsService,
    SettingsStore,
)


@pytest.mark.parametrize(
    "url, expected",
    [
        ("https://api.openai.com", "https://api.openai.com/v1"),
        (
            "https://gateway.example.com/custom/v1/",
            "https://gateway.example.com/custom/v1",
        ),
        ("http://localhost:1234/v1/", "http://localhost:1234/v1"),
        ("http://127.0.0.1:1234", "http://127.0.0.1:1234/v1"),
        ("http://192.168.1.2:8080/v1", "http://192.168.1.2:8080/v1"),
        ("http://10.1.2.3:8080/v1", "http://10.1.2.3:8080/v1"),
        ("http://172.20.1.2:8080/v1", "http://172.20.1.2:8080/v1"),
        ("http://[::1]:1234/v1", "http://[::1]:1234/v1"),
        ("http://[fd12::1]:1234/v1", "http://[fd12::1]:1234/v1"),
        ("https://192.168.1.2:443/v1", "https://192.168.1.2:443/v1"),
        ("https://inference.home/v1", "https://inference.home/v1"),
    ],
)
def test_active_generic_profile_accepts_safe_custom_endpoints(url, expected):
    profile = ProviderProfileCreate(
        name="Custom", kind="openai_compatible", base_url=url
    )
    assert profile.base_url == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://public.example.com/v1",
        "http://8.8.8.8/v1",
        "http://203.0.113.4/v1",
        "http://[2001:db8::1]/v1",
        "http://169.254.169.254/v1",
        "https://169.254.169.254/v1",
        "https://metadata.google.internal/v1",
        "http://0.0.0.0/v1",
        "http://[::]/v1",
        "https://224.0.0.1/v1",
        "https://2130706433/v1",
        "https://127.1/v1",
        "https://0x7f000001/v1",
        "http://user:password@localhost/v1",
        "https://server.example/v1?key=x",
        "https://server.example/v1#fragment",
    ],
)
def test_custom_endpoint_denies_metadata_ambiguous_addresses_and_public_cleartext(url):
    with pytest.raises(ValidationError):
        ProviderProfileCreate(name="Custom", kind="openai_compatible", base_url=url)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url, limit_field",
    [
        ("https://api.openai.com/v1", "max_completion_tokens"),
        ("https://gateway.example.com/v1", "max_tokens"),
        ("http://localhost:1234/v1", "max_tokens"),
        ("https://api.openai.com.evil.example/v1", "max_tokens"),
    ],
)
@pytest.mark.parametrize("key", [None, "fixture-generic-key"])
async def test_generic_stream_and_discovery_use_optional_key_and_endpoint_limit(
    url, limit_field, key
):
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path.endswith("models"):
            return httpx.Response(200, json={"data": [{"id": "fixture-model"}]})
        event = {"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]}
        return httpx.Response(
            200, content=f"data: {json.dumps(event)}\n\ndata: [DONE]\n\n"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        profile = ProviderProfile(
            name="Custom", kind="openai_compatible", base_url=url, model="fixture-model"
        )
        client = build_provider_client(profile, api_key=key, http_client=http)
        assert isinstance(client, OpenAICompatibleClient)
        assert [m.id for m in await client.list_models()] == ["fixture-model"]
        received = [
            e
            async for e in client.stream(
                CompletionRequest(
                    messages=[ChatMessage(role="user", content="Hi")], max_tokens=123
                )
            )
        ]
    assert received[-1].result.message.content == "OK"
    payload = json.loads(seen[1].content)
    assert payload[limit_field] == 123
    assert (
        "max_tokens"
        if limit_field == "max_completion_tokens"
        else "max_completion_tokens"
    ) not in payload
    for req in seen:
        assert req.headers.get("authorization") == (f"Bearer {key}" if key else None)


def test_archived_generic_profile_is_not_reactivated(tmp_path):
    store = SettingsStore(tmp_path / "settings.db")
    historical = ProviderProfile(
        id="historical",
        name="Historical",
        kind="openai_compatible",
        model="old-model",
        archived=True,
        enabled=True,
    )
    store.save_provider(historical)
    service = SettingsService(store, MemorySecretStore())
    created = service.create_provider(
        ProviderProfileCreate(
            name="New", kind="openai_compatible", base_url="http://localhost:1234/v1"
        )
    )
    assert [p.id for p in service.list_providers()] == [created.id]
    assert store.get_provider("historical").archived
    with pytest.raises(ProviderConfigurationError) as raised:
        build_provider_client(historical, api_key="fixture-key")
    assert raised.value.code == "provider_disabled"


def test_headless_generic_selection_can_omit_key():
    cfg = load_config(
        {
            "LLM_PROVIDER": "openai_compatible",
            "OPENAI_BASE_URL": "http://localhost:1234/v1",
            "OPENAI_MODEL": "local-model",
        }
    )
    client = build_llm_client(cfg)
    assert isinstance(client, OpenAICompatibleClient)
    asyncio.run(client.aclose())
    assert cfg.openai_api_key is None
    with pytest.raises(ValueError, match="OPENAI_MODEL"):
        load_config({"LLM_PROVIDER": "openai_compatible"})


def test_generic_config_key_never_appears_in_repr():
    cfg = Config(openai_api_key="fixture-generic-key")
    assert "fixture-generic-key" not in repr(cfg)
