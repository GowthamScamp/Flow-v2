"""
Tavily search adapter. Selected automatically when ``TAVILY_API_KEY`` is set.
Tavily's API is a single POST to /search with the key in the body.

Network/transport failures raise ``SearchError`` rather than returning garbage —
the ``web_search`` tool catches it and hands the model a clean error, keeping the
loop's "errors are recoverable observations" contract.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit, urlunsplit

import httpx

from .base import (
    ExtractedPage,
    SearchError,
    SearchFilters,
    SearchProvider,
    SearchResult,
)
from .http_limits import SearchResponseTooLarge, request_bounded

_ENDPOINT = "https://api.tavily.com/search"
_TIMEOUT_S = 20.0
_MAX_RESULTS = 10
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_TITLE_CHARS = 500
_MAX_URL_CHARS = 4_000
_MAX_SNIPPET_CHARS = 20_000
_MAX_EXTRACT_BYTES = 4_000_000
#: Tavily's pages name 400 characters and, for newer keys, more.
_MAX_QUERY_CHARS = 400


class TavilySearchProvider(SearchProvider):
    name = "tavily"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.tavily.com",
        timeout_seconds: float = _TIMEOUT_S,
        max_results: int = _MAX_RESULTS,
    ) -> None:
        key = api_key.strip()
        if not key:
            raise ValueError("Tavily API key must not be empty")
        parsed = urlsplit(base_url.strip())
        if (
            parsed.scheme != "https"
            or parsed.hostname != "api.tavily.com"
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or parsed.port not in {None, 443}
        ):
            raise ValueError("Tavily base URL must use the official HTTPS API host")
        path = parsed.path.rstrip("/")
        if path not in {"", "/search"}:
            raise ValueError("Tavily base URL must not contain a custom API path")
        timeout = float(timeout_seconds)
        limit = int(max_results)
        if not 1.0 <= timeout <= 120.0:
            raise ValueError("Tavily timeout_seconds must be between 1 and 120")
        if not 1 <= limit <= 100:
            raise ValueError("Tavily max_results must be between 1 and 100")
        netloc = "api.tavily.com" if parsed.port is None else "api.tavily.com:443"
        self._endpoint = urlunsplit(("https", netloc, "/search", "", ""))
        self._extract_endpoint = urlunsplit(("https", netloc, "/extract", "", ""))
        self._api_key = key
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
        payload: dict[str, object] = {
            "api_key": self._api_key,
            "query": _short_query(query),
            "max_results": limit,
            "search_depth": (filters.depth if filters else None) or "basic",
        }
        if filters is not None:
            # Content chunks are what make a result readable without fetching
            # the page; ultra-fast returns a summary per page instead.
            if filters.chunks_per_source and filters.depth != "ultra-fast":
                payload["chunks_per_source"] = max(1, min(3, filters.chunks_per_source))
            if filters.topic:
                payload["topic"] = filters.topic
        if filters is not None and not filters.empty:
            # Dates let the caller drop what falls outside the window.
            payload["include_published_date"] = True
            if filters.recency:
                payload["time_range"] = filters.recency
            if filters.only_domains:
                payload["include_domains"] = list(filters.only_domains)[:300]
            elif filters.prefer_domains:
                payload["include_domains"] = list(filters.prefer_domains)[:300]
                payload["include_domains_mode"] = "prefer"
            if filters.exclude_domains:
                payload["exclude_domains"] = list(filters.exclude_domains)[:150]
        try:
            # HTTPX's read timeout is an inactivity timeout, not a total wall-clock
            # deadline. A service sending one byte at a time could otherwise hold a
            # research run forever.
            async with asyncio.timeout(self._timeout_seconds):
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    resp = await request_bounded(
                        client,
                        "POST",
                        self._endpoint,
                        json=payload,
                        max_bytes=_MAX_RESPONSE_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError(
                f"Tavily did not complete within {self._timeout_seconds:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError(
                f"Tavily response exceeded the {_MAX_RESPONSE_BYTES}-byte limit."
            ) from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach Tavily: {exc}") from exc

        _raise_for_status(resp.status_code, resp.text)

        try:
            data = resp.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("Tavily returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise SearchError("Tavily returned an invalid response object.")
        results = data.get("results") or []
        if not isinstance(results, list):
            raise SearchError("Tavily returned an invalid results list.")
        return [
            SearchResult(
                title=str(r.get("title") or r.get("url") or "untitled")[
                    :_MAX_TITLE_CHARS
                ],
                url=str(r.get("url") or "")[:_MAX_URL_CHARS],
                snippet=str(r.get("content") or r.get("snippet") or "")[
                    :_MAX_SNIPPET_CHARS
                ],
                published=str(r["published_date"])[:40]
                if r.get("published_date")
                else None,
            )
            for r in results[:limit]
            if isinstance(r, dict)
        ]

    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None = None,
        chunks_per_source: int = 3,
        timeout_seconds: float = 10.0,
    ) -> list[ExtractedPage]:
        """Read up to 20 pages through Tavily /extract (basic depth). With a
        query, each page comes back as its passages that best answer it."""

        wanted = [url for url in dict.fromkeys(urls) if url.startswith("http")][:20]
        if not wanted:
            return []
        timeout = max(1.0, min(60.0, float(timeout_seconds)))
        payload: dict[str, object] = {
            "api_key": self._api_key,
            "urls": wanted,
            "extract_depth": "basic",
            "format": "markdown",
            "timeout": timeout,
        }
        if query:
            payload["query"] = _short_query(query)
            payload["chunks_per_source"] = max(1, min(5, int(chunks_per_source)))
        try:
            # The service's own timeout, plus room for the response itself.
            async with asyncio.timeout(timeout + 2.0):
                async with httpx.AsyncClient(timeout=timeout + 2.0) as client:
                    resp = await request_bounded(
                        client,
                        "POST",
                        self._extract_endpoint,
                        json=payload,
                        max_bytes=_MAX_EXTRACT_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError("Tavily extract did not answer in time.") from exc
        except SearchResponseTooLarge as exc:
            raise SearchError("Tavily extract sent an oversized response.") from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach Tavily: {exc}") from exc
        _raise_for_status(resp.status_code, resp.text)
        try:
            data = resp.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("Tavily returned invalid JSON.") from exc
        results = data.get("results") if isinstance(data, dict) else None
        # failed_results lists the pages it could not read; they are simply
        # not returned, and the caller keeps their snippets.
        return [
            ExtractedPage(
                url=str(item.get("url") or "")[:_MAX_URL_CHARS],
                content=str(item.get("raw_content") or "")[:_MAX_SNIPPET_CHARS],
            )
            for item in (results if isinstance(results, list) else [])
            if isinstance(item, dict) and item.get("url") and item.get("raw_content")
        ]


def _short_query(query: str) -> str:
    """At most ``_MAX_QUERY_CHARS``, cut between words. Tavily answers 400 to a
    longer one, and a working key was then shown as unhealthy."""

    text = " ".join(query.split())
    if len(text) <= _MAX_QUERY_CHARS:
        return text
    cut = text[: _MAX_QUERY_CHARS + 1]
    return (cut.rpartition(" ")[0] or cut)[:_MAX_QUERY_CHARS]


def _raise_for_status(status: int, body: str) -> None:
    """Tavily's documented failures, in words the user can act on."""

    if status == 200:
        return
    if status == 401:
        raise SearchError("Tavily rejected the API key (401).")
    if status == 429:
        raise SearchError("Tavily is rate limiting requests (429); try again shortly.")
    if status in {432, 433}:
        raise SearchError(
            "Tavily credits are used up for this key (plan or pay-as-you-go "
            f"limit, {status}). Research continues with the built-in search."
        )
    raise SearchError(f"Tavily returned HTTP {status}: {body[:200]}")
