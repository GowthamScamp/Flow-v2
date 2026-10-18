"""Perplexica search adapter for a user-configured self-hosted instance.

Perplexica (https://github.com/ItzCrazyKns/Perplexica) is an answering engine:
one POST to ``/api/search`` returns a synthesized ``message`` plus the cited
``sources``. It is self-hosted by definition, so loopback/private endpoints are
the expected configuration — the settings normalizer applies the same trust
decision already made for SearXNG (metadata hosts and unsafe addresses stay
hard-blocked, public endpoints require HTTPS), and no stored credential is ever
attached to the request.

Only the current Perplexica API shape is targeted; older builds that require
``focusMode`` get an actionable error instead of silent misbehavior. All
failures raise ``SearchError`` so the ``web_search`` tool keeps the loop's
"errors are recoverable observations" contract.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit, urlunsplit

import httpx

from .base import SearchError, SearchFilters, SearchResponse, SearchResult
from .http_limits import SearchResponseTooLarge, request_bounded

_TIMEOUT_S = 30.0
_MAX_RESULTS = 10
_MAX_RESPONSE_BYTES = 2_000_000
_MAX_TITLE_CHARS = 500
_MAX_URL_CHARS = 4_000
_MAX_SNIPPET_CHARS = 20_000
_MAX_ANSWER_CHARS = 12_000

_OPTIMIZATION_MODES = {"speed", "balanced", "quality"}
#: What Perplexica's ``/api/search`` accepts in ``sources``. Restricting a
#: question to peer-reviewed work or to community discussion is the difference
#: between a web search and research, and the adapter used to hardcode ``web``.
_SOURCES = ("web", "academic", "discussions")
_MAX_SYSTEM_INSTRUCTION_CHARS = 4_000


class PerplexicaSearchProvider:
    name = "perplexica"

    def __init__(
        self,
        base_url: str,
        *,
        timeout_seconds: float = _TIMEOUT_S,
        max_results: int = _MAX_RESULTS,
        chat_provider: str | None = None,
        chat_model: str | None = None,
        embedding_provider: str | None = None,
        embedding_model: str | None = None,
        optimization_mode: str = "balanced",
        sources: list[str] | tuple[str, ...] | None = None,
        system_instructions: str | None = None,
    ) -> None:
        parsed = urlsplit(base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("Perplexica base URL must be an http(s) base URL")
        if parsed.username is not None or parsed.password is not None:
            raise ValueError("Perplexica base URL must not contain credentials")
        if parsed.query or parsed.fragment:
            raise ValueError("Perplexica base URL must not contain a query or fragment")
        path = parsed.path.rstrip("/")
        for suffix in ("/api/search", "/search", "/api"):
            if path.endswith(suffix):
                path = path[: -len(suffix)].rstrip("/")
                break
        timeout = float(timeout_seconds)
        limit = int(max_results)
        if not 1.0 <= timeout <= 120.0:
            raise ValueError("Perplexica timeout_seconds must be between 1 and 120")
        if not 1 <= limit <= 100:
            raise ValueError("Perplexica max_results must be between 1 and 100")
        if optimization_mode not in _OPTIMIZATION_MODES:
            raise ValueError(
                "Perplexica optimization_mode must be speed, balanced, or quality"
            )
        selected = tuple(sources) if sources is not None else ("web",)
        if not selected:
            raise ValueError("Perplexica sources must name at least one source")
        unknown = [item for item in selected if item not in _SOURCES]
        if unknown:
            # Perplexica answers an unknown source with a bare 400, so the user
            # would otherwise see a failure that names nothing they can fix.
            raise ValueError(
                f"Perplexica sources must be drawn from {', '.join(_SOURCES)}; "
                f"got {', '.join(unknown)}"
            )
        self._sources = list(dict.fromkeys(selected))
        instructions = (system_instructions or "").strip()
        self._system_instructions = instructions[:_MAX_SYSTEM_INSTRUCTION_CHARS] or None
        self._endpoint = urlunsplit(
            (parsed.scheme, parsed.netloc, f"{path}/api/search", "", "")
        )
        self._timeout_seconds = timeout
        self._max_results = limit
        self._optimization_mode = optimization_mode
        self._chat_model = (
            {"providerId": chat_provider, "key": chat_model}
            if chat_provider and chat_model
            else None
        )
        self._embedding_model = (
            {"providerId": embedding_provider, "key": embedding_model}
            if embedding_provider and embedding_model
            else None
        )

    @property
    def sources(self) -> list[str]:
        """The corpora this profile is configured to search."""

        return list(self._sources)

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        return (
            await self.search_with_answer(
                query, max_results=max_results, filters=filters
            )
        ).results

    async def search_with_answer(
        self,
        query: str,
        *,
        max_results: int = 5,
        sources: list[str] | None = None,
        filters: SearchFilters | None = None,
    ) -> SearchResponse:
        limit = max(1, min(int(max_results), self._max_results))
        # Perplexica has no domain or date parameters. One "only" site scopes
        # the question; anything else is filtered by the caller.
        if filters is not None and len(filters.only_domains) == 1:
            query = f"site:{filters.only_domains[0]} {query}"
        # A caller may narrow to a subset of the configured corpora for one
        # question; it may not widen past what the user enabled. The caller is
        # expected to have refused a widening already -- this is the backstop.
        selected = (
            [item for item in sources if item in self._sources] or self._sources
            if sources is not None
            else self._sources
        )
        payload: dict[str, object] = {
            "query": query,
            "sources": list(selected),
            "optimizationMode": self._optimization_mode,
            "stream": False,
            "history": [],
        }
        # Omitted rather than sent empty: an empty string would override the
        # framing the Perplexica instance is configured with, which is not the
        # same as declining to add any.
        if self._system_instructions is not None:
            payload["systemInstructions"] = self._system_instructions
        # Omitting the model blocks lets the Perplexica server fall back to its
        # own configured defaults; no key material is ever sent from here.
        if self._chat_model is not None:
            payload["chatModel"] = self._chat_model
        if self._embedding_model is not None:
            payload["embeddingModel"] = self._embedding_model
        try:
            # HTTPX's read timeout is an inactivity timeout, not a total
            # wall-clock deadline (see tavily.py).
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
                f"Perplexica did not complete within {self._timeout_seconds:g} seconds."
            ) from exc
        except SearchResponseTooLarge as exc:
            raise SearchError(
                f"Perplexica response exceeded the {_MAX_RESPONSE_BYTES}-byte limit."
            ) from exc
        except httpx.HTTPError as exc:
            raise SearchError(
                f"could not reach Perplexica at {self._endpoint}: {exc} — is the "
                "instance running?"
            ) from exc

        if resp.status_code == 400:
            detail = resp.text[:300]
            if "model" in detail.lower() or "provider" in detail.lower():
                raise SearchError(
                    "Perplexica rejected the request over model configuration — "
                    "configure its chat/embedding models in Perplexica's own "
                    "settings, or set model overrides on this search profile. "
                    "Older Perplexica versions are not supported; upgrade to a "
                    f"current build. Detail: {detail}"
                )
            raise SearchError(f"Perplexica returned HTTP 400: {detail}")
        if resp.status_code != 200:
            raise SearchError(
                f"Perplexica returned HTTP {resp.status_code}: {resp.text[:200]}"
            )

        try:
            data = resp.json()
        except (ValueError, UnicodeError) as exc:
            raise SearchError("Perplexica returned invalid JSON.") from exc
        if not isinstance(data, dict):
            raise SearchError("Perplexica returned an invalid response object.")
        answer = data.get("message")
        answer_text = (
            str(answer)[:_MAX_ANSWER_CHARS]
            if isinstance(answer, str) and answer.strip()
            else None
        )
        raw_sources = data.get("sources") or []
        if not isinstance(raw_sources, list):
            raise SearchError("Perplexica returned an invalid sources list.")

        results: list[SearchResult] = []
        for item in raw_sources:
            if not isinstance(item, dict):
                continue
            metadata = item.get("metadata")
            metadata = metadata if isinstance(metadata, dict) else {}
            url = str(metadata.get("url") or "").strip()[:_MAX_URL_CHARS]
            parsed = urlsplit(url)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue
            # Older builds used ``pageContent``; current builds use ``content``.
            snippet = item.get("content") or item.get("pageContent") or ""
            results.append(
                SearchResult(
                    title=str(metadata.get("title") or url)[:_MAX_TITLE_CHARS],
                    url=url,
                    snippet=str(snippet)[:_MAX_SNIPPET_CHARS],
                )
            )
            if len(results) >= limit:
                break
        return SearchResponse(
            results=results, answer=answer_text, provider_name=self.name
        )
