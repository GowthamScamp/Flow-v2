from __future__ import annotations

import json

import httpx
import pytest

from app.agent.events import ChatMessage, ToolCall
from app.llm.base import CompletionRequest
from app.llm.factory import build_provider_client
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.http_utils import ProviderProtocolError, ToolCallAccumulator
from app.settings import MemorySecretStore, ProviderProfile
from app.llm.errors import ProviderConfigurationError


async def _collect(client, request):
    return [event async for event in client.stream(request)]


@pytest.mark.asyncio
async def test_openai_compatible_accumulates_sse_tool_calls_and_usage():
    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("authorization")
        seen["payload"] = json.loads(request.content)
        chunks = [
            {
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "id": "call-7",
                                    "type": "function",
                                    "function": {"name": "read_", "arguments": '{"path":"app/'},
                                }
                            ],
                        },
                        "finish_reason": None,
                    }
                ]
            },
            {
                "choices": [
                    {
                        "index": 0,
                        "delta": {
                            "tool_calls": [
                                {
                                    "index": 0,
                                    "function": {"name": "file", "arguments": 'main.py"}'},
                                }
                            ]
                        },
                        "finish_reason": "tool_calls",
                    }
                ]
            },
            {
                "choices": [],
                "usage": {"prompt_tokens": 21, "completion_tokens": 4, "total_tokens": 25},
            },
        ]
        body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})

    request = CompletionRequest(
        messages=[
            ChatMessage(role="system", content="You are an agent"),
            ChatMessage(role="user", content="read it"),
        ],
        tools=[
            {
                "name": "read_file",
                "description": "Read a file",
                "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
            }
        ],
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenAICompatibleClient(
            api_key="sk-test", model="agent-model", base_url="https://api.example.com/v1", client=http
        )
        events = await _collect(client, request)

    done = next(event for event in events if event.type == "done")
    call = done.result.message.tool_calls[0]
    assert done.result.stop_reason == "tool_calls"
    assert call.id == "call-7"
    assert call.name == "read_file"
    assert json.loads(call.arguments) == {"path": "app/main.py"}
    assert done.result.usage.total_tokens == 25
    assert seen["authorization"] == "Bearer sk-test"
    assert seen["payload"]["tools"][0]["function"]["name"] == "read_file"


@pytest.mark.asyncio
async def test_openai_compatible_translates_history_and_streams_text():
    seen_payload = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_payload.update(json.loads(request.content))
        body = (
            'data: {"choices":[{"delta":{"content":"Hi"},"finish_reason":null}]}\n\n'
            'data: {"choices":[{"delta":{"content":"!"},"finish_reason":"stop"}]}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=body)

    history = [
        ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(id="c1", name="echo", arguments='{"text":"x"}')],
        ),
        ChatMessage(role="tool", content="x", tool_call_id="c1", name="echo"),
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(
            OpenAICompatibleClient(api_key="key", model="m", client=http),
            CompletionRequest(messages=history),
        )

    assert [event.delta for event in events if event.type == "text_delta"] == ["Hi", "!"]
    assert seen_payload["messages"][0]["tool_calls"][0]["function"]["arguments"] == '{"text":"x"}'
    assert seen_payload["messages"][1]["tool_call_id"] == "c1"


def test_streamed_tool_arguments_have_a_cumulative_bound():
    calls = ToolCallAccumulator(max_argument_chars=1_024)
    with pytest.raises(ProviderProtocolError, match="tool-argument"):
        calls.add(
            [
                {
                    "index": 0,
                    "function": {"name": "write_file", "arguments": "x" * 1_025},
                }
            ]
        )


@pytest.mark.asyncio
async def test_openai_compatible_rejects_output_beyond_completion_bound():
    async def handler(_request: httpx.Request) -> httpx.Response:
        body = (
            "data: "
            + json.dumps(
                {
                    "choices": [
                        {
                            "delta": {"content": "x" * 16_385},
                            "finish_reason": "stop",
                        }
                    ]
                }
            )
            + "\n\ndata: [DONE]\n\n"
        )
        return httpx.Response(200, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(
            OpenAICompatibleClient(api_key="key", model="m", client=http),
            CompletionRequest(
                messages=[ChatMessage(role="user", content="hi")],
                max_tokens=1,
            ),
        )

    assert events[-1].type == "done"
    assert events[-1].result.stop_reason == "error"
    assert "completion limit" in (events[-1].result.error or "")


@pytest.mark.asyncio
async def test_openai_compatible_model_discovery():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/models"
        return httpx.Response(200, json={"object": "list", "data": [{"id": "model-a"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenAICompatibleClient(api_key="key", model="model-a", client=http)
        models = await client.list_models()
    assert [model.id for model in models] == ["model-a"]


@pytest.mark.asyncio
async def test_openai_compatible_surfaces_http_error_without_leaking_key():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401, json={"error": {"message": "invalid API key do-not-leak"}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenAICompatibleClient(api_key="do-not-leak", model="m", client=http)
        events = await _collect(
            client, CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
        )
    done = events[-1]
    assert done.result.stop_reason == "error"
    assert "invalid API key" in done.result.error
    assert "do-not-leak" not in done.result.error
    assert "[REDACTED]" in done.result.error


def test_profile_factory_never_falls_back_when_secret_or_model_is_missing():
    secrets = MemorySecretStore()
    cloud = ProviderProfile(
        name="OpenRouter", kind="openrouter", model="agent-model", secret_ref="memory:missing"
    )
    with pytest.raises(ProviderConfigurationError) as missing_secret:
        build_provider_client(cloud, secrets=secrets)
    assert missing_secret.value.code == "provider_secret_missing"

    ollama = ProviderProfile(name="Ollama", kind="ollama", model="")
    with pytest.raises(ProviderConfigurationError) as missing_model:
        build_provider_client(ollama)
    assert missing_model.value.code == "model_missing"


@pytest.mark.asyncio
async def test_openai_compatible_retries_transient_http_failure():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(
            200,
            content=(
                'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}\n\n'
                "data: [DONE]\n\n"
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenAICompatibleClient(
            api_key="key", model="m", client=http, max_retries=1, base_backoff=0.0
        )
        events = await _collect(
            client, CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
        )
    assert calls == 2
    assert [event.type for event in events] == ["retry", "text_delta", "done"]
