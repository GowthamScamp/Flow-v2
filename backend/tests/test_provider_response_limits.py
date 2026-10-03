from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest

from app.agent.events import ChatMessage
from app.llm import ollama_client as ollama_module
from app.llm import openai_compatible_client as openai_module
from app.llm.base import CompletionRequest
from app.llm.http_utils import ProviderProtocolError
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import OpenAICompatibleClient


class _CountingBody(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks
        self.read_count = 0
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            self.read_count += 1
            yield chunk

    async def aclose(self) -> None:
        self.closed = True


def _provider(kind: str, http: httpx.AsyncClient):
    if kind == "openai":
        return OpenAICompatibleClient(
            api_key="secret",
            model="model",
            client=http,
            max_retries=0,
        )
    return OllamaClient(model="model", client=http, max_retries=0)


def _module(kind: str):
    return openai_module if kind == "openai" else ollama_module


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "ollama"])
async def test_provider_model_discovery_stops_chunked_body_at_limit(monkeypatch, kind):
    body = _CountingBody([b"abc", b"def", b"must-not-be-read"])

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=body)

    monkeypatch.setattr(_module(kind), "_MAX_JSON_RESPONSE_BYTES", 5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(ProviderProtocolError, match="5 MB limit"):
            await _provider(kind, http).list_models()

    assert body.read_count == 2
    assert body.closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "ollama"])
async def test_provider_error_body_stops_chunked_download_at_limit(monkeypatch, kind):
    body = _CountingBody([b"abc", b"def", b"must-not-be-read"])

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, stream=body)

    monkeypatch.setattr(_module(kind), "_MAX_ERROR_RESPONSE_BYTES", 5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in _provider(kind, http).stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert events[-1].type == "done"
    assert events[-1].result.stop_reason == "error"
    assert "error response exceeded 1 MB" in (events[-1].result.error or "")
    assert body.read_count == 2
    assert body.closed is True


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["openai", "ollama"])
async def test_provider_stream_rejects_unterminated_frame_before_growth(
    monkeypatch, kind
):
    body = _CountingBody([b"abc", b"def", b"must-not-be-read"])

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=body)

    monkeypatch.setattr(_module(kind), "_MAX_STREAM_LINE_BYTES", 5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = [
            event
            async for event in _provider(kind, http).stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="hello")])
            )
        ]

    assert events[-1].type == "done"
    assert events[-1].result.stop_reason == "error"
    assert "exceeded the 1 MB limit" in (events[-1].result.error or "")
    assert body.read_count == 2
    assert body.closed is True
