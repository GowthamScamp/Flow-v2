"""DuckDuckGo HTML fallback adapter — the built-in, no-key search provider.

This is a best-effort fallback that parses the public ``html.duckduckgo.com``
endpoint with the stdlib ``HTMLParser``; DuckDuckGo may change its markup or
rate-limit automated queries at any time. The ``FallbackSearchProvider`` chain
makes either failure non-fatal: a configured Tavily, Exa, Brave or SearXNG
profile is always preferred, and a DuckDuckGo failure surfaces as an actionable
``SearchError`` observation, never fabricated results.

The host is pinned — no user-configurable base URL — so this provider can never
be redirected at an internal service.
"""

from __future__ import annotations

import asyncio
import time
from html.parser import HTMLParser
from typing import Protocol
from urllib.parse import parse_qs, urlsplit

import httpx

from ..research.web import HostPacer, current_policy
from .base import SearchError, SearchFilters, SearchResult, scoped_search
from .http_limits import SearchResponseTooLarge, request_bounded

#: DuckDuckGo's ``df`` window for each recency.
_DATE_FILTER = {"day": "d", "week": "w", "month": "m", "year": "y"}
#: Exclusions written into the query as ``-site:`` operators, at most.
_MAX_EXCLUSIONS = 5

_ENDPOINT = "https://html.duckduckgo.com/html/"
_TIMEOUT_S = 15.0
_MAX_RESULTS = 10
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_TITLE_CHARS = 500
_MAX_URL_CHARS = 4_000
_MAX_SNIPPET_CHARS = 20_000

#: Seconds to wait before each retry while DuckDuckGo rate-limits this
#: client. It blocks a burst of automated queries for a few seconds, and three
#: research workers searching at once were such a burst (B-100).
RATE_LIMIT_BACKOFF_S: tuple[float, ...] = (3.0, 8.0)
#: Once a query has waited out its backoff and is still blocked, DuckDuckGo
#: is left alone this long: every query in the meantime fails at once, naming
#: the key-free alternatives, instead of each spending the backoff again.
BLOCK_PAUSE_S = 60.0
#: ``time.monotonic()`` until which DuckDuckGo is left alone.
_blocked_until = 0.0

_RATE_LIMITED = (
    "DuckDuckGo is rate-limiting automated queries right now. Do not repeat "
    "the search: use search_wikipedia or search_papers, or fetch_page a page "
    "you know; a Tavily, Exa, Brave or SearXNG search profile avoids this."
)


class _Pacer(Protocol):
    async def wait(self, url: str) -> None: ...


#: Spaces queries when no research fetch policy is installed (tests, tools).
_FALLBACK_PACER = HostPacer()


def _pacer() -> _Pacer:
    policy = current_policy()
    return policy.pacer if policy is not None else _FALLBACK_PACER


async def _sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


# The html endpoint serves an empty shell to unknown user agents.
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)


def _unwrap_redirect(href: str) -> str:
    """Resolve DDG's ``//duckduckgo.com/l/?uddg=<urlencoded>`` redirect links."""

    candidate = href.strip()
    if candidate.startswith("//"):
        candidate = f"https:{candidate}"
    parsed = urlsplit(candidate)
    if (
        parsed.hostname
        and parsed.hostname.endswith("duckduckgo.com")
        and parsed.path.startswith("/l/")
    ):
        # ``parse_qs`` has decoded it: decoding again would turn a %20 or %26
        # that belongs to the address into a space or an ampersand.
        return parse_qs(parsed.query).get("uddg", [""])[0]
    return candidate


class _DDGResultParser(HTMLParser):
    """Collects ``result__a`` anchors (title + href) and ``result__snippet`` text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[dict[str, str]] = []
        self._in_title = False
        self._in_snippet = False
        self._current: dict[str, str] | None = None
        self._is_ad = False

    @staticmethod
    def _classes(attrs: list[tuple[str, str | None]]) -> set[str]:
        for key, value in attrs:
            if key == "class" and value:
                return set(value.split())
        return set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        classes = self._classes(attrs)
        if "result--ad" in classes or "result--ad--small" in classes:
            self._is_ad = True
            return
        if tag == "a" and "result__a" in classes:
            href = next((v for k, v in attrs if k == "href" and v), "")
            if self._is_ad:
                self._is_ad = False
                return
            self._current = {"href": href, "title": "", "snippet": ""}
            self.results.append(self._current)
            self._in_title = True
        elif "result__snippet" in classes and self._current is not None:
            self._in_snippet = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title:
            self._in_title = False
        elif self._in_snippet and tag in {"a", "div", "td", "span"}:
            self._in_snippet = False

    def handle_data(self, data: str) -> None:
        if self._current is None:
            return
        if self._in_title:
            self._current["title"] += data
        elif self._in_snippet:
            self._current["snippet"] += data


class DuckDuckGoSearchProvider:
    name = "duckduckgo"

    def __init__(
        self,
        *,
        timeout_seconds: float = _TIMEOUT_S,
        max_results: int = _MAX_RESULTS,
    ) -> None:
        timeout = float(timeout_seconds)
        limit = int(max_results)
        if not 1.0 <= timeout <= 120.0:
            raise ValueError("DuckDuckGo timeout_seconds must be between 1 and 120")
        if not 1 <= limit <= 30:
            raise ValueError("DuckDuckGo max_results must be between 1 and 30")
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
            _DATE_FILTER.get(filters.recency) if filters and filters.recency else None
        )
        excluded = "".join(
            f" -site:{domain}"
            for domain in (filters.exclude_domains if filters else ())[:_MAX_EXCLUSIONS]
        )

        async def once(text: str, count: int) -> list[SearchResult]:
            return await self._search_once(text + excluded, count, window)

        return await scoped_search(once, query, limit, filters)

    async def _search_once(
        self, query: str, limit: int, window: str | None
    ) -> list[SearchResult]:
        global _blocked_until
        remaining = _blocked_until - time.monotonic()
        if remaining > 0:
            raise SearchError(
                "DuckDuckGo is rate-limiting automated queries from this computer "
                f"for about {remaining:.0f} s more. Do not repeat the search: use "
                "search_wikipedia or search_papers, or fetch_page a page you know; "
                "a Tavily, Exa, Brave or SearXNG profile avoids this."
            )
        form = {"q": query, "kl": "wt-wt"}
        if window:
            form["df"] = window
        for delay in (0.0, *RATE_LIMIT_BACKOFF_S):
            if delay:
                # Waiting out the block, then asking once more, answers far more
                # often than failing the worker's search at once.
                await _sleep(delay)
            body = await self._post(form)
            if body is not None:
                return self._parse(body, limit)
        _blocked_until = time.monotonic() + BLOCK_PAUSE_S
        raise SearchError(_RATE_LIMITED)

    async def _post(self, form: dict[str, str]) -> str | None:
        """The results page, or None while DuckDuckGo rate-limits this client."""

        await _pacer().wait(_ENDPOINT)
        try:
            async with asyncio.timeout(self._timeout_seconds):
                async with httpx.AsyncClient(timeout=self._timeout_seconds) as client:
                    resp = await request_bounded(
                        client,
                        "POST",
                        _ENDPOINT,
                        data=form,
                        headers={
                            "User-Agent": _USER_AGENT,
                            "Accept": "text/html",
                            "Content-Type": "application/x-www-form-urlencoded",
                        },
                        max_bytes=_MAX_RESPONSE_BYTES,
                    )
        except TimeoutError as exc:
            raise SearchError(
                f"DuckDuckGo did not complete within {self._timeout_seconds:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError(
                f"DuckDuckGo response exceeded the {_MAX_RESPONSE_BYTES}-byte limit."
            ) from exc
        except httpx.HTTPError as exc:
            raise SearchError(f"could not reach DuckDuckGo: {exc}") from exc

        if resp.status_code in {202, 403, 429}:
            return None
        if resp.status_code != 200:
            raise SearchError(f"DuckDuckGo returned HTTP {resp.status_code}.")
        body = resp.text
        # Its challenge page: the same block, served as a 200.
        if "anomaly-modal" in body or "challenge-form" in body:
            return None
        return body

    def _parse(self, body: str, limit: int) -> list[SearchResult]:
        parser = _DDGResultParser()
        try:
            parser.feed(body)
            parser.close()
        except Exception as exc:  # HTMLParser rarely raises, but never crash the loop
            raise SearchError("DuckDuckGo returned unparseable HTML.") from exc

        output: list[SearchResult] = []
        for item in parser.results:
            url = _unwrap_redirect(item["href"])[:_MAX_URL_CHARS]
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            title = " ".join(item["title"].split())[:_MAX_TITLE_CHARS]
            snippet = " ".join(item["snippet"].split())[:_MAX_SNIPPET_CHARS]
            output.append(SearchResult(title=title or url, url=url, snippet=snippet))
            if len(output) >= limit:
                break
        if not output:
            raise SearchError(
                "DuckDuckGo returned no parseable results — its markup may have "
                "changed, or the query was blocked. Configure a Tavily, Exa, Brave "
                "or SearXNG search profile for reliable results."
            )
        return output
