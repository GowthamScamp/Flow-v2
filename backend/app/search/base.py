"""
The search-provider seam. ``web_search`` only ever talks to this ``SearchProvider``
protocol, so swapping Tavily for another provider (or the mock) changes nothing in
the tool or the loop — same pattern as the LLM adapter.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol, runtime_checkable

Recency = Literal["day", "week", "month", "year"]

#: How far back each recency window reaches.
RECENCY_DAYS: dict[str, int] = {"day": 1, "week": 7, "month": 31, "year": 366}
#: An "only these sites" search fans out to at most this many scoped queries
#: on an engine that cannot take a list of domains.
MAX_SCOPED_QUERIES = 3


class SearchError(Exception):
    """A configured search service could not satisfy a query."""


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str
    #: Publication date when the provider reports one (ISO or free text).
    published: str | None = None


@dataclass(frozen=True)
class SearchFilters:
    """What one search should keep to, as far as the engine can.

    Engines with domain parameters (Tavily, Exa) get the lists; the rest get
    ``site:`` scoping where it is reliable. Recency becomes each engine's own
    window parameter. The caller filters the results again either way, so an
    engine that ignores a filter cannot let a result through.
    """

    recency: Recency | None = None
    only_domains: tuple[str, ...] = ()
    prefer_domains: tuple[str, ...] = ()
    exclude_domains: tuple[str, ...] = ()

    @property
    def empty(self) -> bool:
        return not (
            self.recency
            or self.only_domains
            or self.prefer_domains
            or self.exclude_domains
        )

    def since(self, now: datetime | None = None) -> datetime | None:
        """The earliest publication date the recency window admits."""

        if self.recency is None:
            return None
        return (now or datetime.now(UTC)) - timedelta(days=RECENCY_DAYS[self.recency])


SearchOnce = Callable[[str, int], Awaitable["list[SearchResult]"]]


async def scoped_search(
    search_once: SearchOnce, query: str, max_results: int, filters: SearchFilters | None
) -> list[SearchResult]:
    """``site:``-scoped queries for an engine with no domain parameters.

    One "only" site is one scoped query; several fan out to one query each
    (at most ``MAX_SCOPED_QUERIES``), merged in turn so every site is heard.
    """

    domains = filters.only_domains[:MAX_SCOPED_QUERIES] if filters else ()
    if not domains:
        return await search_once(query, max_results)
    batches = [
        await search_once(f"site:{domain} {query}", max_results) for domain in domains
    ]
    merged: list[SearchResult] = []
    seen: set[str] = set()
    for index in range(max(len(batch) for batch in batches)):
        for batch in batches:
            if index < len(batch) and batch[index].url not in seen:
                seen.add(batch[index].url)
                merged.append(batch[index])
    return merged[:max_results]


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
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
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
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]: ...

    async def search_with_answer(
        self,
        query: str,
        *,
        max_results: int = 5,
        sources: list[str] | None = None,
        filters: SearchFilters | None = None,
    ) -> SearchResponse:
        """``sources`` narrows this one question to a subset of the configured
        corpora. Providers with no corpus concept ignore it."""
        ...


class UnavailableSearchProvider:
    """Actionable production default when no real provider is configured."""

    name = "unconfigured"

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        del query, max_results, filters
        raise SearchError(
            "No real search provider is configured. Add a Tavily API key, set "
            "SEARXNG_URL to a trusted SearXNG instance, configure a Perplexica "
            "profile, or enable the built-in DuckDuckGo fallback. Mock search is "
            "demo/test-only."
        )


async def search_with(
    provider: SearchProvider,
    query: str,
    *,
    max_results: int,
    filters: SearchFilters | None = None,
) -> list[SearchResult]:
    """``provider.search``, passing filters only when there are some: an engine
    written before filters existed still answers an unfiltered question."""

    if filters is None:
        return await provider.search(query, max_results=max_results)
    return await provider.search(query, max_results=max_results, filters=filters)


async def answer_with(
    provider: AnswerSearchProvider,
    query: str,
    *,
    max_results: int,
    sources: list[str] | None = None,
    filters: SearchFilters | None = None,
) -> SearchResponse:
    """``provider.search_with_answer``, passing each option only when set."""

    if sources is not None and filters is not None:
        return await provider.search_with_answer(
            query, max_results=max_results, sources=sources, filters=filters
        )
    if sources is not None:
        return await provider.search_with_answer(
            query, max_results=max_results, sources=sources
        )
    if filters is not None:
        return await provider.search_with_answer(
            query, max_results=max_results, filters=filters
        )
    return await provider.search_with_answer(query, max_results=max_results)
