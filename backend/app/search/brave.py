"""Brave Search adapter: GET https://api.search.brave.com/res/v1/web/search.

The key goes in the ``X-Subscription-Token`` header. Verified against
recorded responses; not run live (no key in this environment).
"""

from __future__ import annotations

import asyncio
import html
import re

import httpx

from .base import (
    SearchError,
    SearchFilters,
    SearchProvider,
    SearchResult,
    scoped_search,
)
from .http_limits import SearchResponseTooLarge, request_bounded

#: Brave's ``freshness`` window for each recency.
_FRESHNESS = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}

_ENDPOINT = "https://api.search.brave.com/res/v1/web/search"
_MAX_RESPONSE_BYTES = 3_000_000
_TAGS = re.compile(r"<[^>]+>")


def _text(value: object) -> str:
    """Words from Brave's HTML: its <strong> marks go, and ``&#x27;`` is an
    apostrophe."""

    return html.unescape(_TAGS.sub("", str(value or "")))


def parse_brave(data: object, limit: int) -> list[SearchResult]:
    if not isinstance(data, dict):
        raise SearchError("Brave returned an invalid response object.")
    web = data.get("web")
    items = web.get("results") if isinstance(web, dict) else []
    if not isinstance(items, list):
        raise SearchError("Brave returned an invalid results list.")
    results = []
    for item in items[:limit]:
        if not isinstance(item, dict) or not item.get("url"):
            continue
        snippet = _text(item.get("description"))
        extra = item.get("extra_snippets")
        if isinstance(extra, list) and extra:
            snippet += " … " + " … ".join(_text(part) for part in extra[:2])
        published = item.get("page_age") or item.get("age")
        results.append(
            SearchResult(
                title=_text(item.get("title") or item["url"])[:500],
                url=str(item["url"])[:4_000],
                snippet=" ".join(snippet.split())[:2_000],
                published=str(published)[:40] if published else None,
            )
        )
    return results


class BraveSearchProvider(SearchProvider):
    name = "brave"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = 20.0,
        max_results: int = 10,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Brave API key must not be empty")
        if not 1.0 <= float(timeout_seconds) <= 120.0:
            raise ValueError("Brave timeout_seconds must be between 1 and 120")
        self._api_key = api_key.strip()
        self._timeout = float(timeout_seconds)
        # The API caps one page at 20 results.
        self._max_results = max(1, min(int(max_results), 20))

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        limit = max(1, min(int(max_results), self._max_results))
        window = (
            _FRESHNESS.get(filters.recency) if filters and filters.recency else None
        )

        async def once(text: str, count: int) -> list[SearchResult]:
            return await self._search_once(text, count, window)

        return await scoped_search(once, query, limit, filters)

    async def _search_once(
        self, query: str, limit: int, window: str | None
    ) -> list[SearchResult]:
        params = {"q": query, "count": str(limit), "extra_snippets": "true"}
        if window:
            params["freshness"] = window
        try:
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await request_bounded(
                        client,
                        "GET",
                        _ENDPOINT,
                        params=params,
                        headers={
                            "X-Subscription-Token": self._api_key,
                            "Accept": "application/json",
                        },
                        max_bytes=_MAX_RESPONSE_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError(
                f"Brave did not complete within {self._timeout:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError("Brave sent an oversized response.") from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach Brave: {exc}") from exc
        if response.status_code in {401, 403}:
            raise SearchError(f"Brave rejected the API key ({response.status_code}).")
        if response.status_code == 429:
            raise SearchError("Brave is rate limiting requests (429).")
        if response.status_code != 200:
            raise SearchError(f"Brave returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("Brave returned invalid JSON.") from exc
        return parse_brave(data, limit)
