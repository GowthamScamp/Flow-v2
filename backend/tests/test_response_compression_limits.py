"""Regressions for decoder amplification and per-event streaming bounds.

``aiter_bytes`` yields *decoded* data, so HTTPX expands a whole transport chunk
through the gzip/br/zstd decoder before any byte accounting can run. A few
kilobytes of compressed input can become gigabytes inside that decoder, which no
downstream limit could bound. Every outbound HTTP surface therefore declines
content-codings, and a ``Content-Length`` that describes a compressed body is
ignored rather than compared against a decoded budget.
"""

from __future__ import annotations

import gzip
import zlib
from collections.abc import AsyncIterator

import httpx
import pytest

from app.agent.events import ChatMessage
from app.llm import ollama_client as ollama_module
from app.llm import openai_compatible_client as openai_module
from app.llm.base import CompletionRequest
from app.llm.http_limits import read_bounded_body
from app.llm.http_utils import ProviderProtocolError
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.openrouter_client import OpenRouterClient
from app.search.http_limits import SearchResponseTooLarge, request_bounded


def _provider(kind: str, http: httpx.AsyncClient):
    if kind == "openai":
        return OpenAICompatibleClient(
            api_key="secret", model="model", client=http, max_retries=0
        )
    if kind == "openrouter":
        return OpenRouterClient(
            api_key="secret", model="model", client=http, max_retries=0
        )
    return OllamaClient(model="model", client=http, max_retries=0)


def _module(kind: str):
    return ollama_module if kind == "ollama" else openai_module


# --------------------------------------------------------------------------
# Outbound requests decline content-codings
# --------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "openrouter", "ollama"])
async def test_provider_requests_decline_content_encoding(kind):
    seen: list[httpx.Headers] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, json={"data": [], "models": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await _provider(kind, http).list_models()

    assert seen, "the adapter never issued a request"
    assert seen[0]["accept-encoding"] == "identity"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "openrouter", "ollama"])
async def test_provider_streaming_declines_content_encoding(kind):
    seen: list[httpx.Headers] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, text='data: {"choices":[]}\n\ndata: [DONE]\n\n')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async for _event in _provider(kind, http).stream(
            CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
        ):
            pass

    assert seen, "the adapter never issued a streaming request"
    assert seen[-1]["accept-encoding"] == "identity"


@pytest.mark.asyncio
async def test_search_requests_decline_content_encoding_at_the_choke_point():
    """Applied inside ``request_bounded`` so a new backend cannot forget it."""

    seen: list[httpx.Headers] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await request_bounded(
            http, "GET", "https://search.example/api", max_bytes=1_000
        )

    assert seen[0]["accept-encoding"] == "identity"


@pytest.mark.asyncio
async def test_search_caller_headers_survive_the_identity_default():
    seen: list[httpx.Headers] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await request_bounded(
            http,
            "GET",
            "https://search.example/api",
            max_bytes=1_000,
            headers={"Accept": "application/json"},
        )

    assert seen[0]["accept-encoding"] == "identity"
    assert seen[0]["accept"] == "application/json"


# --------------------------------------------------------------------------
# A compressed Content-Length must not be trusted as a decoded budget
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_compressed_content_length_is_not_trusted_as_a_decoded_budget():
    """A tiny compressed length must not wave through a huge decoded body.

    The declared length describes the *compressed* body. Comparing it against a
    decoded ceiling would let a bomb pass the pre-check, so the header is
    ignored under a content-coding and the running total does the enforcing.
    """

    payload = b"A" * 5_000_000
    compressed = gzip.compress(payload)
    assert len(compressed) < 10_000, "fixture should be strongly compressible"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=compressed,
            headers={
                "Content-Encoding": "gzip",
                "Content-Length": str(len(compressed)),
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async with http.stream("GET", "https://provider.example/models") as response:
            with pytest.raises(ProviderProtocolError, match="too large"):
                await read_bounded_body(
                    response, max_bytes=100_000, too_large_message="too large"
                )


@pytest.mark.asyncio
async def test_identity_content_length_still_short_circuits_before_reading():
    """Without a coding the header is meaningful, so refuse before the socket read."""

    read = False

    class _Body(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            nonlocal read
            read = True
            yield b"x" * 200

        async def aclose(self) -> None:
            return None

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=_Body(), headers={"Content-Length": "200"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async with http.stream("GET", "https://provider.example/models") as response:
            with pytest.raises(ProviderProtocolError, match="too large"):
                await read_bounded_body(
                    response, max_bytes=50, too_large_message="too large"
                )

    assert read is False


@pytest.mark.asyncio
async def test_search_compressed_body_is_bounded_by_the_running_total():
    compressed = zlib.compress(b"B" * 5_000_000)

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=compressed,
            headers={
                "Content-Encoding": "deflate",
                "Content-Length": str(len(compressed)),
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(SearchResponseTooLarge):
            await request_bounded(
                http, "GET", "https://search.example/api", max_bytes=100_000
            )


# --------------------------------------------------------------------------
# Per-event SSE assembly
# --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sse_event_split_across_data_lines_is_bounded(monkeypatch):
    """Each line is bounded, but an event assembled from many must be too.

    Without a per-event ceiling a single event could accumulate the whole
    cumulative stream budget in a list and double it again when joined.
    """

    monkeypatch.setattr(openai_module, "_MAX_STREAM_EVENT_BYTES", 4_096)

    def frames() -> bytes:
        line = b"data: " + b"x" * 512 + b"\n"
        return line * 200 + b"\n"

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=frames())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in _provider("openai", http).stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
            )
        ]

    assert events[-1].type == "done"
    assert events[-1].result.stop_reason == "error"
    assert "event exceeded the 2 MB limit" in (events[-1].result.error or "")


@pytest.mark.asyncio
async def test_multi_line_sse_event_under_the_bound_still_reassembles():
    """The bound must not break legitimate multi-line `data:` events."""

    body = (
        'data: {"choices":[{"delta":\ndata: {"content":"hello"}}]}\n\ndata: [DONE]\n\n'
    )

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in _provider("openai", http).stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
            )
        ]

    text = "".join(event.delta for event in events if event.type == "text_delta")
    assert text == "hello"
