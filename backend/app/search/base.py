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


@runtime_checkable
class SearchProvider(Protocol):
    #: "tavily" | "mock" — for display/health.
    name: str

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        ...


class UnavailableSearchProvider:
    """Actionable production default when no real provider is configured."""

    name = "unconfigured"

    async def search(self, query: str, *, max_results: int = 5) -> list[SearchResult]:
        del query, max_results
        raise SearchError(
            "No real search provider is configured. Add a Tavily API key or set "
            "SEARXNG_URL to a trusted SearXNG instance. Mock search is demo/test-only."
        )
