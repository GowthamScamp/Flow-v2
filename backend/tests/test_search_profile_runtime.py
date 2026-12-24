from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.search.base import SearchError, UnavailableSearchProvider
from app.search.searxng import SearXNGSearchProvider
from app.search.select import (
    build_persisted_search_provider,
    build_profile_search_provider,
)
from app.search.tavily import TavilySearchProvider
from app.settings import (
    AppSettings,
    MemorySecretStore,
    SearchProfile,
    SearchProfileCreate,
    SettingsService,
    SettingsStore,
)


class _Response:
    status_code = 200
    text = ""

    def __init__(self, results):
        self._results = results

    def json(self):
        return {"results": self._results}


@pytest.mark.asyncio
async def test_tavily_profile_builder_honors_timeout_and_result_ceiling(monkeypatch):
    from app.search import tavily

    class Client:
        timeout = None
        request = None

        def __init__(self, *, timeout):
            type(self).timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, *, json, headers=None):
            # `request_bounded` sends `Accept-Encoding: identity` on every call
            # so no search backend can reintroduce decoder amplification.
            type(self).request = (url, json)
            type(self).headers = headers
            return _Response(
                [
                    {
                        "title": f"Result {index}",
                        "url": f"https://example.com/{index}",
                        "content": "Evidence",
                    }
                    for index in range(6)
                ]
            )

    monkeypatch.setattr(tavily.httpx, "AsyncClient", Client)
    profile = SearchProfile(
        id="tavily",
        name="Tavily",
        kind="tavily",
        max_results=3,
        timeout_seconds=7.5,
    )
    provider = build_profile_search_provider(profile, api_key="tvly-test")
    assert isinstance(provider, TavilySearchProvider)

    results = await provider.search("evidence", max_results=20)
    assert Client.timeout == 7.5
    assert Client.request[0] == "https://api.tavily.com/search"
    assert Client.request[1]["max_results"] == 3
    assert Client.headers["Accept-Encoding"] == "identity"
    assert len(results) == 3


@pytest.mark.asyncio
async def test_searxng_profile_builder_honors_timeout_and_result_ceiling(monkeypatch):
    from app.search import searxng

    class Client:
        timeout = None
        request = None

        def __init__(self, *, timeout):
            type(self).timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, url, *, params, headers):
            type(self).request = (url, params, headers)
            return _Response(
                [
                    {
                        "title": f"Result {index}",
                        "url": f"https://example.com/{index}",
                        "content": "Evidence",
                    }
                    for index in range(5)
                ]
            )

    monkeypatch.setattr(searxng.httpx, "AsyncClient", Client)
    profile = SearchProfile(
        id="searx",
        name="SearXNG",
        kind="searxng",
        base_url="http://127.0.0.1:8888/searx",
        max_results=2,
        timeout_seconds=6,
    )
    provider = build_profile_search_provider(profile)
    assert isinstance(provider, SearXNGSearchProvider)

    results = await provider.search("evidence", max_results=20)
    assert Client.timeout == 6
    assert Client.request[0] == "http://127.0.0.1:8888/searx/search"
    assert Client.request[1]["format"] == "json"
    assert len(results) == 2


def test_profile_builder_never_falls_back_and_persisted_builder_resolves_selection(
    tmp_path,
):
    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    service.create_search_profile(
        SearchProfileCreate(
            id="selected",
            name="Selected Tavily",
            kind="tavily",
            api_key="tvly-selected",
        )
    )
    settings = AppSettings()
    settings.research.selected_search_profile_id = "selected"
    service.save_settings(settings)

    assert isinstance(build_persisted_search_provider(service), TavilySearchProvider)
    assert isinstance(
        build_persisted_search_provider(
            SettingsService(
                SettingsStore(tmp_path / "empty-settings.db"), MemorySecretStore()
            )
        ),
        UnavailableSearchProvider,
    )

    missing_key = SearchProfile(name="No key", kind="tavily")
    with pytest.raises(SearchError, match="not configured"):
        build_profile_search_provider(missing_key)
    disabled = SearchProfile(name="Disabled", kind="searxng", enabled=False)
    with pytest.raises(SearchError, match="disabled"):
        build_profile_search_provider(disabled)


@pytest.mark.asyncio
async def test_a_long_question_is_cut_between_words_for_tavily(monkeypatch):
    """Tavily answers 400 "Query is too long", and Flow then showed a working
    key as unhealthy."""

    from app.search import tavily

    asked: list[dict] = []

    async def request(_client, _method, _url, *, json, max_bytes):
        asked.append(json)
        if len(json["query"]) > 400:
            return SimpleNamespace(status_code=400, text="Query is too long.")
        return SimpleNamespace(status_code=200, text="", json=lambda: {"results": []})

    monkeypatch.setattr(tavily, "request_bounded", request)
    provider = TavilySearchProvider("tvly-test")
    question = "why does the tower lean " * 90

    assert await provider.search(question) == []
    await provider.search("a short\n question")
    await provider.extract(["https://a.org"], query=question)

    long, short, extract = (item["query"] for item in asked)
    assert 380 < len(long) <= 400 and question.startswith(long + " ")
    assert short == "a short question"
    assert extract == long
