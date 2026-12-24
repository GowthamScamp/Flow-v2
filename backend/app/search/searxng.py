"""SearXNG JSON search adapter for a user-configured trusted instance."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit, urlunsplit

import httpx

from .base import (
    SearchError,
    SearchFilters,
    SearchProvider,
    SearchResult,
    scoped_search,
)
from .http_limits import SearchResponseTooLarge, request_bounded

#: SearXNG documents day, month and year; a week asks for the month and the
#: caller's date filter does the rest.
_TIME_RANGE = {"day": "day", "week": "month", "month": "month", "year": "year"}

_TIMEOUT_S = 20.0
_MAX_RESULTS = 10
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_TITLE_CHARS = 500
_MAX_URL_CHARS = 4_000
_MAX_SNIPPET_CHARS = 20_000


class SearXNGSearchProvider(SearchProvider):
    name = "searxng"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = _TIMEOUT_S,
        max_results: int = _MAX_RESULTS,
    ) -> None:
        parsed = urlsplit(base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("SEARXNG_URL must be an http(s) base URL.")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("SEARXNG_URL must not contain credentials.")
        path = parsed.path.rstrip("/")
        if path.endswith("/search"):
            path = path[:-7]
        timeout = float(timeout_seconds)
        limit = int(max_results)
        if not 1.0 <= timeout <= 120.0:
            raise ValueError("SearXNG timeout_seconds must be between 1 and 120")
        if not 1 <= limit <= 100:
            raise ValueError("SearXNG max_results must be between 1 and 100")
        self._endpoint = urlunsplit(
            (parsed.scheme, parsed.netloc, f"{path}/search", "", "")
        )
        self._timeout_seconds = timeout
        self._max_results = limit

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        limit = max(1, min(int(max_results), self._max_results))
        window = (
            _TIME_RANGE.get(filters.recency) if filters and filters.recency else None
        )

        async def once(text: str, count: int) -> list[SearchResult]:
            return await self._search_once(text, count, window)

        return await scoped_search(once, query, limit, filters)

    async def _search_once(
        self, query: str, limit: int, window: str | None
    ) -> list[SearchResult]:
        params = {"q": query, "format": "json", "safesearch": "1"}
        if window:
            params["time_range"] = window
        try:
            async with asyncio.timeout(self._timeout_seconds):
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    response = await request_bounded(
                        client,
                        "GET",
                        self._endpoint,
                        params=params,
                        headers={
                            "Accept": "application/json",
                            "User-Agent": "flow-research/2.0",
                        },
                        max_bytes=_MAX_RESPONSE_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError(
                f"SearXNG did not complete within {self._timeout_seconds:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError(
                f"SearXNG response exceeded the {_MAX_RESPONSE_BYTES}-byte limit."
            ) from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach SearXNG: {exc}") from exc
        if response.status_code != 200:
            raise SearchError(
                f"SearXNG returned HTTP {response.status_code}: {response.text[:200]}"
            )
        try:
            payload = response.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("SearXNG returned invalid JSON.") from exc
        if not isinstance(payload, dict):
            raise SearchError("SearXNG returned an invalid response object.")
        raw_results = payload.get("results") or []
        if not isinstance(raw_results, list):
            raise SearchError("SearXNG returned an invalid results list.")

        output: list[SearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()[:_MAX_URL_CHARS]
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            output.append(
                SearchResult(
                    title=str(item.get("title") or url)[:_MAX_TITLE_CHARS],
                    url=url,
                    snippet=str(item.get("content") or item.get("snippet") or "")[
                        :_MAX_SNIPPET_CHARS
                    ],
                    published=str(item["publishedDate"])[:40]
                    if item.get("publishedDate")
                    else None,
                )
            )
            if len(output) >= limit:
                break
        return output
