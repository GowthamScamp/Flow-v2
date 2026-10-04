"""All provider transports obey the same bounded, pre-output retry contract."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest

from app.agent.events import ChatMessage
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.llm.errors import ProviderError
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.openrouter_client import OpenRouterClient
from app.llm.retry import RetryPolicy, retry_after_seconds, stream_with_retry
from app.settings.models import ProviderKind

PROVIDERS = ["openai", "openrouter", "vllm", "ollama"]


def adapter(provider, http):
    if provider == "ollama":
        return OllamaClient(model="fixture", client=http, max_retries=1, base_backoff=0)
    if provider == "openrouter":
        return OpenRouterClient(
            api_key="fixture-key",
            model="fixture",
            client=http,
            max_retries=1,
            base_backoff=0,
        )
    extra = (
        {"provider_kind": ProviderKind.VLLM, "base_url": "http://127.0.0.1:8000/v1"}
        if provider == "vllm"
        else {}
    )
    return OpenAICompatibleClient(
        api_key="fixture-key",
        model="fixture",
        client=http,
        max_retries=1,
        base_backoff=0,
        **extra,
    )


def success(provider):
    if provider == "ollama":
        return httpx.Response(200, content='{"message":{"content":"OK"},"done":true}\n')
    return httpx.Response(
        200,
        content=(
            'data: {"choices":[{"delta":{"content":"OK"},'
            '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        ),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("status", [408, 425, 429, 500, 502, 503, 504, 529])
async def test_every_transient_status_retries_once_before_output(provider, status):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return (
            httpx.Response(status, json={"error": "temporary"})
            if calls == 1
            else success(provider)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in adapter(provider, http).stream(
                CompletionRequest(messages=[ChatMessage("user", "test")])
            )
        ]
    assert calls == 2
    assert [event.type for event in events] == ["retry", "text_delta", "done"]
    assert events[-1].result.stop_reason == "end_turn"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("status", [400, 401, 403, 413, 422, 501, 505])
async def test_permanent_status_never_retries_even_with_transient_label(
    provider, status
):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            status,
            json={"error": {"message": "failed", "metadata": {"error_type": "server"}}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in adapter(provider, http).stream(
                CompletionRequest(messages=[])
            )
        ]
    assert calls == 1
    assert len(events) == 1 and events[0].result.stop_reason == "error"


@pytest.mark.parametrize("attempt,ceiling", [(1, 0.5), (2, 1), (7, 30), (100, 30)])
def test_full_jitter_uses_the_exponential_ceiling(attempt, ceiling, monkeypatch):
    def uniform(low, high):
        assert low == 0 and high == ceiling
        return high / 2

    monkeypatch.setattr("app.llm.retry.random.uniform", uniform)
    assert RetryPolicy().delay(attempt, RuntimeError("failed")) == ceiling / 2


@pytest.mark.parametrize(
    "headers,expected",
    [
        ({"Retry-After": "120"}, 60),
        ({"retry-after-ms": "120000"}, 60),
        ({"retry-after": "2", "retry-after-ms": "3000"}, 3),
        ({"retry-after": "nan", "retry-after-ms": "inf"}, None),
        ({"retry-after": "invalid"}, None),
        ({"retry-after": "Sun, 04 Oct 2026 00:00:07 GMT"}, 7),
    ],
)
def test_retry_header_parsing_is_finite_bounded_and_date_aware(headers, expected):
    assert (
        retry_after_seconds(headers, now=datetime(2026, 10, 4, tzinfo=UTC)) == expected
    )


def test_server_hint_is_a_floor_for_jitter(monkeypatch):
    monkeypatch.setattr("app.llm.retry.random.uniform", lambda low, high: high)
    assert RetryPolicy().delay(1, ProviderError("busy", retry_after=7)) == 7


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "error_type", [httpx.ConnectError, httpx.ReadTimeout, httpx.WriteError]
)
async def test_transient_transport_failure_retries_before_output(provider, error_type):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise error_type("fixture transport failure", request=request)
        return success(provider)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in adapter(provider, http).stream(
                CompletionRequest(messages=[])
            )
        ]
    assert calls == 2 and events[-1].result.stop_reason == "end_turn"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_request_cancellation_closes_the_response_immediately(provider):
    started = asyncio.Event()
    closed = asyncio.Event()

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            started.set()
            await asyncio.Event().wait()
            yield b""

        async def aclose(self):
            closed.set()

    async def handler(request):
        return httpx.Response(200, stream=Body())

    async def consume(client):
        return [event async for event in client.stream(CompletionRequest(messages=[]))]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        task = asyncio.create_task(consume(adapter(provider, http)))
        await asyncio.wait_for(started.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert closed.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_explicit_stream_close_releases_a_partial_http_response(provider):
    closed = asyncio.Event()

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            if provider == "ollama":
                yield b'{"message":{"content":"partial"},"done":false}\n'
            else:
                yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            await asyncio.Event().wait()

        async def aclose(self):
            closed.set()

    async def handler(request):
        return httpx.Response(200, stream=Body())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        stream = adapter(provider, http).stream(CompletionRequest(messages=[]))
        assert (await anext(stream)).type == "text_delta"
        await stream.aclose()
        assert closed.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind", ["auth", "invalid_request", "context_length", "cancelled"]
)
async def test_permanent_typed_failure_cannot_be_retried_by_a_misleading_flag(kind):
    calls = 0

    async def operation():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise ProviderError("permanent", kind=kind, retryable=True)
        yield StreamDone(CompletionResult(ChatMessage("assistant", "OK"), "end_turn"))

    events = [
        event
        async for event in stream_with_retry(
            operation, policy=RetryPolicy(base_backoff=0), format_error=str
        )
    ]
    assert calls == 1 and events[-1].result.stop_reason == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "openrouter", "ollama"])
async def test_owned_http_client_uses_connect_and_idle_read_deadlines(provider):
    if provider == "ollama":
        client = OllamaClient(model="fixture")
    else:
        client_type = (
            OpenRouterClient if provider == "openrouter" else OpenAICompatibleClient
        )
        client = client_type(api_key="fixture-key", model="fixture")
    try:
        assert client._client.timeout.connect == 10
        assert client._client.timeout.read == 90
    finally:
        await client.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize("channel", ["text", "thinking"])
async def test_visible_output_prevents_transport_retries(provider, channel):
    calls = 0

    class Body(httpx.AsyncByteStream):
        async def __aiter__(self):
            if provider == "ollama":
                key = "content" if channel == "text" else "thinking"
                chunk = {"message": {key: "partial"}, "done": False}
                yield (json.dumps(chunk) + "\n").encode()
            else:
                key = "content" if channel == "text" else "reasoning_content"
                chunk = {"choices": [{"delta": {key: "partial"}}]}
                yield (f"data: {json.dumps(chunk)}\n\n").encode()
            raise httpx.ReadError("fixture stream failure")

    async def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=Body())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in adapter(provider, http).stream(
                CompletionRequest(messages=[])
            )
        ]
    assert calls == 1
    assert [event.type for event in events] == [
        "text_delta" if channel == "text" else "reasoning_delta",
        "done",
    ]
    assert events[-1].result.stop_reason == "error"


@pytest.mark.parametrize(
    "fields",
    [
        {"max_retries": -1},
        {"max_retries": 11},
        {"base_backoff": float("nan")},
        {"base_backoff": -0.5},
        {"cap": 31},
        {"cap": float("inf")},
    ],
)
def test_retry_budgets_are_validated(fields):
    with pytest.raises(ValueError):
        RetryPolicy(**fields)


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
@pytest.mark.parametrize(
    "header,value,expected", [("retry-after", "2", 2), ("retry-after-ms", "250", 0.25)]
)
async def test_each_provider_honors_retry_headers(
    provider, header, value, expected, monkeypatch
):
    delays = []

    async def sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return (
            httpx.Response(429, headers={header: value}, json={"error": "busy"})
            if calls == 1
            else success(provider)
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in adapter(provider, http).stream(
                CompletionRequest(messages=[])
            )
        ]
    assert events[0].delay_s == expected
    assert delays == [expected]


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", PROVIDERS)
async def test_cancellation_during_backoff_prevents_another_http_call(provider):
    calls = 0
    retry_seen = asyncio.Event()

    async def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(
            429, headers={"retry-after": "60"}, json={"error": "busy"}
        )

    async def consume(client):
        async for event in client.stream(CompletionRequest(messages=[])):
            if event.type == "retry":
                retry_seen.set()

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        task = asyncio.create_task(consume(adapter(provider, http)))
        await asyncio.wait_for(retry_seen.wait(), timeout=2)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert calls == 1
