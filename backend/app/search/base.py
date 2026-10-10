"""
The search-provider seam. ``web_search`` only ever talks to this ``SearchProvider``
protocol, so swapping Tavily for another provider (or the mock) changes nothing in
the tool or the loop — same pattern as the LLM adapter.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class SearchError(Exception):
    """A configured search service could not satisfy a query."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    #: Publication date when the provider reports one (ISO or free text).
    published: str | None = None


@dataclass
class SearchResponse:
    """Results plus the optional synthesized answer some engines return.

    Plain providers never produce this; answer-capable ones (Perplexica) do.
    ``provider_name`` records which backend actually served the query so a
    fallback chain can surface the truth to the UI.
    """

    results: list[SearchResult]
    answer: str | None = None
    provider_name: str = ""


@runtime_checkable
class SearchProvider(Protocol):
    #: "tavily" | "mock" — for display/health.
    @property
    def name(self) -> str: ...

    async def search(
        self, query: str, *, max_results: int = 5
    ) -> list[SearchResult]: ...


@runtime_checkable
class AnswerSearchProvider(Protocol):
    """Optional capability: engines that synthesize an answer alongside sources.

    Callers feature-detect with ``isinstance(provider, AnswerSearchProvider)``;
    existing plain providers are untouched by this widening.
    """

    @property
    def name(self) -> str: ...

    async def search(
        self, query: str, *, max_results: int = 5
    ) -> list[SearchResult]: ...

    async def search_with_answer(
        self, query: str, *, max_results: int = 5, sources: list[str] | None = None
    ) -> SearchResponse:
        """``sources`` narrows this one question to a subset of the configured
        corpora. Providers with no corpus concept ignore it."""
        ...


class UnavailableSearchProvider:
    """Actionable production default when no real provider is configured."""

    name = "unconfigured"

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        del query, max_results
        raise SearchError(
            "No real search provider is configured. Add a Tavily API key, set "
            "SEARXNG_URL to a trusted SearXNG instance, configure a Perplexica "
            "profile, or enable the built-in DuckDuckGo fallback. Mock search is "
            "demo/test-only."
        )
