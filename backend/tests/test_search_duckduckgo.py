"""DuckDuckGoSearchProvider: fixture-HTML parsing and resource safety."""

from __future__ import annotations

import asyncio
from urllib.parse import quote

import httpx
import pytest

from app.search.base import SearchError
from app.search.duckduckgo import DuckDuckGoSearchProvider

_FIXTURE = """
<html><body>
<div class="results">
  <div class="result result--ad">
    <a class="result__a" href="//duckduckgo.com/l/?uddg={ad}">Sponsored thing</a>
    <a class="result__snippet">Buy now.</a>
  </div>
  <div class="result">
    <a class="result__a" href="//duckduckgo.com/l/?uddg={one}">First <b>Result</b></a>
    <a class="result__snippet">Snippet <b>one</b> text.</a>
  </div>
  <div class="result">
    <a class="result__a" href="https://plain.example/direct">Second Result</a>
    <div class="result__snippet">Snippet two text.</div>
  </div>
  <div class="result">
    <a class="result__a" href="javascript:alert(1)">Bad scheme</a>
  </div>
</div>
</body></html>
""".format(
    ad=quote("https://ads.example/click", safe=""),
    one=quote("https://one.example/page?x=1", safe=""),
)


def _patch_client(monkeypatch, handler) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    transport = httpx.MockTransport(wrapped)
    original = httpx.AsyncClient

    def factory(*args, **kwargs):
        kwargs["transport"] = transport
        return original(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", factory)
    return seen


def test_parses_results_unwraps_redirects_and_drops_ads(monkeypatch):
    seen = _patch_client(
        monkeypatch, lambda request: httpx.Response(200, text=_FIXTURE)
    )
    results = asyncio.run(DuckDuckGoSearchProvider().search("test query"))
    assert seen[0].url.host == "html.duckduckgo.com"
    assert seen[0].method == "POST"
    urls = [r.url for r in results]
    assert urls == ["https://one.example/page?x=1", "https://plain.example/direct"]
    assert results[0].title == "First Result"
    assert results[0].snippet == "Snippet one text."
    assert all("ads.example" not in u for u in urls)


def test_max_results_respected(monkeypatch):
    _patch_client(monkeypatch, lambda request: httpx.Response(200, text=_FIXTURE))
    results = asyncio.run(DuckDuckGoSearchProvider().search("q", max_results=1))
    assert len(results) == 1


# One status a test: patched twice in one test, the client kept the first answer,
# so a loop over the three only ever saw 202.
@pytest.mark.parametrize("status", [202, 403, 429])
def test_rate_limit_statuses_are_actionable(monkeypatch, status):
    _patch_client(monkeypatch, lambda request: httpx.Response(status, text=""))
    with pytest.raises(SearchError, match="rate-limiting"):
        asyncio.run(DuckDuckGoSearchProvider().search("q"))


def test_bot_wall_marker_is_actionable(monkeypatch):
    _patch_client(
        monkeypatch,
        lambda request: httpx.Response(200, text='<div id="anomaly-modal"></div>'),
    )
    with pytest.raises(SearchError, match="automated"):
        asyncio.run(DuckDuckGoSearchProvider().search("q"))


def test_empty_markup_is_an_error_not_fabrication(monkeypatch):
    _patch_client(
        monkeypatch, lambda request: httpx.Response(200, text="<html></html>")
    )
    with pytest.raises(SearchError, match="no parseable results"):
        asyncio.run(DuckDuckGoSearchProvider().search("q"))


def test_oversize_response_rejected(monkeypatch):
    _patch_client(
        monkeypatch,
        lambda request: httpx.Response(200, text="x" * 2_100_000),
    )
    with pytest.raises(SearchError, match="byte limit"):
        asyncio.run(DuckDuckGoSearchProvider().search("q"))


def test_constructor_bounds():
    with pytest.raises(ValueError):
        DuckDuckGoSearchProvider(timeout_seconds=0.1)
    with pytest.raises(ValueError):
        DuckDuckGoSearchProvider(max_results=100)
