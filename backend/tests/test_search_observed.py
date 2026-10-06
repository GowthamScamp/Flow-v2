"""Search-profile health follows real use, not only the Test button (B-046)."""

from __future__ import annotations

from typing import cast

import pytest

from app.search.base import (
    AnswerSearchProvider,
    SearchError,
    SearchResponse,
    SearchResult,
)
from app.search.duckduckgo import DuckDuckGoSearchProvider
from app.search.observed import observe_search_health, unwrap_observed
from app.search.select import wrap_with_fallback
from app.settings import SearchProfile, SearchProfileHealth, SettingsService
from app.ws import _search_health_observer

RESULT = SearchResult(title="Page", url="https://example.test/page", snippet="text")


class _Plain:
    name = "searxng"

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        del query, max_results
        if self.fail:
            raise SearchError("upstream returned 502")
        return [RESULT]


class _Answering(_Plain):
    name = "perplexica"

    def __init__(self) -> None:
        super().__init__()
        self.sources = ["web"]
        self.seen_sources: list[str] | None = None

    async def search_with_answer(
        self, query: str, *, max_results: int = 5, sources: list[str] | None = None
    ) -> SearchResponse:
        self.seen_sources = sources
        return SearchResponse(
            results=[RESULT], answer="An answer.", provider_name=self.name
        )


class _Recorder:
    def __init__(self) -> None:
        self.outcomes: list[tuple[bool, str | None]] = []

    async def __call__(self, healthy: bool, error: str | None) -> None:
        self.outcomes.append((healthy, error))


async def test_reports_success_and_returns_results_unchanged() -> None:
    recorder = _Recorder()
    provider = observe_search_health(_Plain(), recorder)

    assert await provider.search("q") == [RESULT]
    assert provider.name == "searxng"
    assert provider.sources is None
    assert recorder.outcomes == [(True, None)]


async def test_reports_failure_and_reraises_the_original_error() -> None:
    recorder = _Recorder()
    provider = observe_search_health(_Plain(fail=True), recorder)

    with pytest.raises(SearchError, match="502"):
        await provider.search("q")
    assert recorder.outcomes == [(False, "upstream returned 502")]


async def test_answer_capability_and_corpora_survive_the_wrapper() -> None:
    recorder = _Recorder()
    inner = _Answering()
    provider = observe_search_health(inner, recorder)

    assert isinstance(provider, AnswerSearchProvider)
    assert not isinstance(
        observe_search_health(_Plain(), recorder), AnswerSearchProvider
    )
    assert provider.sources == ["web"]
    response = await provider.search_with_answer("q", sources=["academic"])
    assert response.answer == "An answer."
    assert inner.seen_sources == ["academic"]
    assert recorder.outcomes == [(True, None)]


def test_an_observed_duckduckgo_profile_is_not_chained_behind_itself() -> None:
    async def ignore(healthy: bool, error: str | None) -> None:
        del healthy, error

    observed = observe_search_health(DuckDuckGoSearchProvider(), ignore)

    assert wrap_with_fallback(observed) is observed
    assert isinstance(unwrap_observed(observed), DuckDuckGoSearchProvider)


class _Profile:
    id = "search-1"

    def __init__(self, health: SearchProfileHealth) -> None:
        self.last_health = health


class _Settings:
    def __init__(self) -> None:
        self.writes: list[tuple[str, bool, str | None]] = []

    def record_search_health(
        self, profile_id: str, *, healthy: bool, error: str | None = None
    ) -> None:
        self.writes.append((profile_id, healthy, error))


async def test_only_a_change_of_health_is_persisted() -> None:
    settings = _Settings()
    observe = _search_health_observer(
        cast(SettingsService, settings),
        cast(SearchProfile, _Profile(SearchProfileHealth.UNKNOWN)),
    )

    await observe(True, None)
    await observe(True, None)
    await observe(False, "timed out")
    await observe(False, "timed out")
    await observe(True, None)

    assert settings.writes == [
        ("search-1", True, None),
        ("search-1", False, "timed out"),
        ("search-1", True, None),
    ]


async def test_an_already_healthy_profile_is_not_rewritten() -> None:
    settings = _Settings()
    observe = _search_health_observer(
        cast(SettingsService, settings),
        cast(SearchProfile, _Profile(SearchProfileHealth.HEALTHY)),
    )

    await observe(True, None)

    assert settings.writes == []
