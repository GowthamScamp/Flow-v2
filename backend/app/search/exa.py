"""Exa search adapter: POST https://api.exa.ai/search with an ``x-api-key``.

Exa returns page text with each result, so the snippet is the page's own
opening rather than a search-engine summary. Verified against recorded
responses; not run live (no key in this environment).
"""

from __future__ import annotations

import asyncio

import httpx

from .base import SearchError, SearchFilters, SearchProvider, SearchResult
from .http_limits import SearchResponseTooLarge, request_bounded

_ENDPOINT = "https://api.exa.ai/search"
_MAX_RESPONSE_BYTES = 3_000_000
_SNIPPET_CHARS = 1_500


def parse_exa(data: object, limit: int) -> list[SearchResult]:
    if not isinstance(data, dict) or not isinstance(data.get("results"), list):
        raise SearchError("Exa returned an invalid response object.")
    results = []
    for item in data["results"][:limit]:
        if not isinstance(item, dict) or not item.get("url"):
            continue
        highlights = item.get("highlights")
        snippet = (
            " … ".join(str(part) for part in highlights[:3])
            if isinstance(highlights, list) and highlights
            else str(item.get("text") or item.get("summary") or "")
        )
        results.append(
            SearchResult(
                title=str(item.get("title") or item["url"])[:500],
                url=str(item["url"])[:4_000],
                snippet=" ".join(snippet.split())[:_SNIPPET_CHARS],
                published=str(item["publishedDate"])[:40]
                if item.get("publishedDate")
                else None,
            )
        )
    return results


class ExaSearchProvider(SearchProvider):
    name = "exa"

    def __init__(
        self,
        api_key: str,
        *,
        timeout_seconds: float = 20.0,
        max_results: int = 10,
    ) -> None:
        if not api_key.strip():
            raise ValueError("Exa API key must not be empty")
        if not 1.0 <= float(timeout_seconds) <= 120.0:
            raise ValueError("Exa timeout_seconds must be between 1 and 120")
        self._api_key = api_key.strip()
        self._timeout = float(timeout_seconds)
        self._max_results = max(1, min(int(max_results), 100))

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        limit = max(1, min(int(max_results), self._max_results))
        payload: dict[str, object] = {
            "query": query,
            "numResults": limit,
            "type": "auto",
            "contents": {"text": {"maxCharacters": _SNIPPET_CHARS}},
        }
        if filters is not None:
            if filters.only_domains:
                payload["includeDomains"] = list(filters.only_domains)
            if filters.exclude_domains:
                payload["excludeDomains"] = list(filters.exclude_domains)
            since = filters.since()
            if since is not None:
                payload["startPublishedDate"] = since.strftime("%Y-%m-%dT%H:%M:%S.000Z")
        try:
            async with asyncio.timeout(self._timeout):
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await request_bounded(
                        client,
                        "POST",
                        _ENDPOINT,
                        json=payload,
                        headers={"x-api-key": self._api_key},
                        max_bytes=_MAX_RESPONSE_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError(
                f"Exa did not complete within {self._timeout:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError("Exa sent an oversized response.") from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach Exa: {exc}") from exc
        if response.status_code in {401, 403}:
            raise SearchError(f"Exa rejected the API key ({response.status_code}).")
        if response.status_code == 429:
            raise SearchError("Exa is rate limiting requests (429).")
        if response.status_code != 200:
            raise SearchError(f"Exa returned HTTP {response.status_code}.")
        try:
            data = response.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("Exa returned invalid JSON.") from exc
        return parse_exa(data, limit)
