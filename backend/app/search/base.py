"""
The search-provider seam. ``web_search`` only ever talks to this ``SearchProvider``
protocol, so swapping Tavily for another provider (or the mock) changes nothing in
the tool or the loop — same pattern as the LLM adapter.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol, runtime_checkable

Recency = Literal["day", "week", "month", "year"]
#: Tavily's search depths, fastest first: what a search may trade for speed.
SearchDepth = Literal["ultra-fast", "fast", "basic", "advanced"]
Topic = Literal["general", "news", "finance"]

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
    #: How to run the search, for engines that let us choose (Tavily); the
    #: rest ignore these. They narrow nothing, so they are not filters for
    #: ``empty``.
    depth: SearchDepth | None = None
    chunks_per_source: int | None = None
    topic: Topic | None = None

    @property
    def empty(self) -> bool:
        return not (
            self.recency
            or self.only_domains
            or self.prefer_domains
            or self.exclude_domains
        )

    def tuned(self, hints: SearchFilters | None) -> SearchFilters:
        """These filters with ``hints``' depth, chunks and topic, where set."""

        if hints is None:
            return self
        return replace(
            self,
            depth=hints.depth or self.depth,
            chunks_per_source=hints.chunks_per_source or self.chunks_per_source,
            topic=hints.topic or self.topic,
        )

    def since(self, now: datetime | None = None) -> datetime | None:
        """The earliest publication date the recency window admits."""

        if self.recency is None:
            return None
        return (now or datetime.now(UTC)) - timedelta(days=RECENCY_DAYS[self.recency])


@dataclass
class ExtractedPage:
    """A page's text as an extract service returned it: with a query, the
    passages that best answer it."""

    url: str
    content: str


@runtime_checkable
class PageExtractor(Protocol):
    """A search provider that can also read pages for us (Tavily /extract)."""

    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None = None,
        chunks_per_source: int = 3,
        timeout_seconds: float = 10.0,
    ) -> list[ExtractedPage]: ...


def extractor_of(provider: object | None) -> PageExtractor | None:
    """The extract-capable provider behind ``provider``'s wrappers, if any."""

    seen = 0
    current = provider
    while current is not None and seen < 4:
        if isinstance(current, PageExtractor):
            return current
        inner = getattr(current, "inner", None)
        if inner is None:
            providers = getattr(current, "_providers", None)
            if isinstance(providers, list):
                return next(
                    (item for item in providers if isinstance(item, PageExtractor)),
                    None,
                )
        current = inner
        seen += 1
    return None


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
            "No real search provider is configured. Add a Tavily, Exa or Brave "
            "API key, set SEARXNG_URL to a trusted SearXNG instance, or enable "
            "the built-in DuckDuckGo fallback. Mock search is demo/test-only."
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

    if filters is None or (filters.empty and not _takes_filters(provider)):
        # Hints alone (depth, passages) are optional: an engine that predates
        # them answers without.
        return await provider.search(query, max_results=max_results)
    return await provider.search(query, max_results=max_results, filters=filters)


def _takes_filters(provider: SearchProvider) -> bool:
    try:
        parameters = inspect.signature(provider.search).parameters
    except (TypeError, ValueError):
        return False
    return "filters" in parameters or any(
        item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()
    )
