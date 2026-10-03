"""PerplexicaSearchProvider: payload shape, parsing, and resource safety."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.search.base import AnswerSearchProvider, SearchError
from app.search.perplexica import PerplexicaSearchProvider


def _provider(**kwargs) -> PerplexicaSearchProvider:
    return PerplexicaSearchProvider("http://127.0.0.1:3000", **kwargs)


def _transport_capturing(payloads: list[dict], response: httpx.Response | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        payloads.append(json.loads(request.content.decode("utf-8")))
        if response is not None:
            return response
        return httpx.Response(
            200,
            json={
                "message": "Synthesized answer.",
                "sources": [
                    {
                        "content": "snippet one",
                        "metadata": {"title": "One", "url": "https://one.example/a"},
                    },
                    {
                        "pageContent": "legacy snippet",
                        "metadata": {"title": "Two", "url": "https://two.example/b"},
                    },
                    {
                        "content": "bad url ignored",
                        "metadata": {"title": "Nope", "url": "ftp://three.example"},
                    },
                ],
            },
        )

    return httpx.MockTransport(handler)


def _patch_client(monkeypatch, transport: httpx.MockTransport) -> None:
    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_is_answer_capable():
    assert isinstance(_provider(), AnswerSearchProvider)


def test_base_url_validation_and_endpoint_normalization():
    assert _provider()._endpoint == "http://127.0.0.1:3000/api/search"
    for raw in (
        "http://127.0.0.1:3000/api/search",
        "http://127.0.0.1:3000/api",
        "http://127.0.0.1:3000/",
    ):
        assert (
            PerplexicaSearchProvider(raw)._endpoint
            == "http://127.0.0.1:3000/api/search"
        )
    with pytest.raises(ValueError):
        PerplexicaSearchProvider("http://user:pw@127.0.0.1:3000")
    with pytest.raises(ValueError):
        PerplexicaSearchProvider("http://127.0.0.1:3000/?q=1")
    with pytest.raises(ValueError):
        _provider(optimization_mode="turbo")


def test_model_overrides_omitted_when_unset(monkeypatch):
    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    asyncio.run(_provider().search("q"))
    body = payloads[0]
    assert "chatModel" not in body
    assert "embeddingModel" not in body
    assert body["sources"] == ["web"]
    assert body["stream"] is False
    assert body["optimizationMode"] == "balanced"


def test_model_overrides_sent_without_key_material(monkeypatch):
    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    provider = _provider(
        chat_provider="prov-1",
        chat_model="gpt-x",
        embedding_provider="prov-2",
        embedding_model="embed-y",
    )
    asyncio.run(provider.search("q"))
    body = payloads[0]
    assert body["chatModel"] == {"providerId": "prov-1", "key": "gpt-x"}
    assert body["embeddingModel"] == {"providerId": "prov-2", "key": "embed-y"}
    assert "api_key" not in json.dumps(body).lower()


def test_answer_and_sources_parsed(monkeypatch):
    _patch_client(monkeypatch, _transport_capturing([]))
    response = asyncio.run(_provider().search_with_answer("q"))
    assert response.answer == "Synthesized answer."
    assert response.provider_name == "perplexica"
    assert [r.url for r in response.results] == [
        "https://one.example/a",
        "https://two.example/b",
    ]
    assert response.results[1].snippet == "legacy snippet"


def test_model_configuration_400_is_actionable(monkeypatch):
    payloads: list[dict] = []
    resp = httpx.Response(400, json={"message": "chat model provider missing"})
    _patch_client(monkeypatch, _transport_capturing(payloads, resp))
    with pytest.raises(SearchError, match="model"):
        asyncio.run(_provider().search("q"))


def test_connection_error_names_endpoint(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    _patch_client(monkeypatch, httpx.MockTransport(handler))
    with pytest.raises(
        SearchError, match=r"is the\n?.*instance running|instance running"
    ):
        asyncio.run(_provider().search("q"))


def test_oversize_response_rejected(monkeypatch):
    big = httpx.Response(
        200,
        content=b'{"message": "' + b"x" * 2_100_000 + b'", "sources": []}',
        headers={"content-type": "application/json"},
    )
    _patch_client(monkeypatch, _transport_capturing([], big))
    with pytest.raises(SearchError, match="byte limit"):
        asyncio.run(_provider().search("q"))


def test_invalid_json_rejected(monkeypatch):
    bad = httpx.Response(200, content=b"<html>not json</html>")
    _patch_client(monkeypatch, _transport_capturing([], bad))
    with pytest.raises(SearchError, match="invalid JSON"):
        asyncio.run(_provider().search("q"))


# -- source scoping and analyst framing -------------------------------------


def test_sources_default_to_the_web_when_unconfigured(monkeypatch):
    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    asyncio.run(_provider().search("q"))

    assert payloads[0]["sources"] == ["web"]


def test_configured_sources_are_sent(monkeypatch):
    """Perplexica can search beyond the open web, and research needs that.

    The adapter hardcoded ``["web"]``, so an analyst had no way to restrict a
    question to peer-reviewed work or to community discussion -- the single
    most useful knob the API offers was unreachable.
    """

    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    asyncio.run(_provider(sources=["academic", "discussions"]).search("q"))

    assert payloads[0]["sources"] == ["academic", "discussions"]


def test_unknown_sources_are_refused_rather_than_sent(monkeypatch):
    # Perplexica answers an unknown source with a 400 that names nothing
    # actionable. Refusing here gives the user an error they can act on.
    with pytest.raises(ValueError, match="sources"):
        _provider(sources=["web", "telepathy"])
    with pytest.raises(ValueError, match="sources"):
        _provider(sources=[])


def test_system_instructions_are_sent_when_set(monkeypatch):
    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    asyncio.run(
        _provider(
            system_instructions="Answer as an analyst; separate fact from inference."
        ).search("q")
    )

    assert payloads[0]["systemInstructions"] == (
        "Answer as an analyst; separate fact from inference."
    )


def test_system_instructions_omitted_when_unset(monkeypatch):
    # Sending an empty string is not the same as sending nothing: it would
    # override whatever framing the Perplexica instance is configured with.
    payloads: list[dict] = []
    _patch_client(monkeypatch, _transport_capturing(payloads))
    asyncio.run(_provider().search("q"))

    assert "systemInstructions" not in payloads[0]
    asyncio.run(_provider(system_instructions="   ").search("q"))
    assert "systemInstructions" not in payloads[1]
