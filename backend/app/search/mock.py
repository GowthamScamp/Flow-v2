"""
Offline mock search provider — used when no Tavily key is set, so research mode is
runnable with no key. It returns deterministic, clearly-labelled placeholder
results derived from the query, so a transcript is obviously "mock data" and never
mistaken for real sources.
"""

from __future__ import annotations

from .base import SearchFilters, SearchProvider, SearchResult


class MockSearchProvider(SearchProvider):
    name = "mock"

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        del filters
        slug = "-".join(query.lower().split())[:60] or "query"
        n = max(1, min(max_results, 5))
        return [
            SearchResult(
                title=f"[MOCK] Result {i + 1} for “{query}”",
                url=f"https://example.com/mock/{slug}/{i + 1}",
                snippet=(
                    f"This is placeholder result {i + 1} for the query “{query}”. "
                    "Set TAVILY_API_KEY in .env for real web search."
                ),
            )
            for i in range(n)
        ]
