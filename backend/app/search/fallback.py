"""Availability-based fallback chain over ordered search providers.

Wraps the user's selected provider (if any) plus the built-in no-key
DuckDuckGo fallback so research keeps working when the primary is down,
misconfigured, or rate-limited. Failures are remembered per provider with a
cooldown so a dead backend is not retried on every query, and any success
resets its counter. All-providers-failed raises one aggregated ``SearchError``
— never fabricated results.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from .base import (
    AnswerSearchProvider,
    SearchError,
    SearchFilters,
    SearchProvider,
    SearchResponse,
    SearchResult,
    answer_with,
    search_with,
)


@dataclass
class _Health:
    consecutive_failures: int = 0
    retry_after: float = 0.0


class FallbackSearchProvider:
    def __init__(
        self,
        providers: list[SearchProvider],
        *,
        failure_threshold: int = 2,
        cooldown_seconds: float = 120.0,
    ) -> None:
        if not providers:
            raise ValueError("FallbackSearchProvider requires at least one provider")
        self._providers = list(providers)
        self._failure_threshold = max(1, int(failure_threshold))
        self._cooldown_seconds = max(0.0, float(cooldown_seconds))
        self._health: dict[str, _Health] = {}
        self._active = self._providers[0].name
        self._last_switch: tuple[str, str] | None = None

    @property
    def name(self) -> str:
        return f"auto:{self._active}"

    @property
    def sources(self) -> list[str] | None:
        """The corpora the user enabled, taken from the first provider that has any.

        `web_search` reads this to decide whether a per-question narrowing is
        allowed. Without it the chain -- which wraps the selected profile by
        default -- looked like a provider with no corpus concept, so a model's
        narrowing was silently dropped and a request for a corpus the user
        never enabled was not refused.
        """

        for provider in self._providers:
            configured = getattr(provider, "sources", None)
            if configured is not None:
                return list(configured)
        return None

    def consume_switch(self) -> tuple[str, str] | None:
        """One-shot (from, to) of the most recent provider switch, then cleared."""

        switch, self._last_switch = self._last_switch, None
        return switch

    def _eligible(self, provider: SearchProvider, now: float) -> bool:
        health = self._health.get(provider.name)
        if health is None or health.consecutive_failures < self._failure_threshold:
            return True
        return now >= health.retry_after

    def _record_failure(self, provider: SearchProvider, now: float) -> None:
        health = self._health.setdefault(provider.name, _Health())
        health.consecutive_failures += 1
        if health.consecutive_failures >= self._failure_threshold:
            health.retry_after = now + self._cooldown_seconds

    def _record_success(self, provider: SearchProvider) -> None:
        self._health.pop(provider.name, None)
        if provider.name != self._active:
            self._last_switch = (self._active, provider.name)
            self._active = provider.name

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        response = await self._run(
            query, max_results=max_results, want_answer=False, filters=filters
        )
        return response.results

    async def search_with_answer(
        self,
        query: str,
        *,
        max_results: int = 5,
        sources: list[str] | None = None,
        filters: SearchFilters | None = None,
    ) -> SearchResponse:
        return await self._run(
            query,
            max_results=max_results,
            want_answer=True,
            sources=sources,
            filters=filters,
        )

    async def _run(
        self,
        query: str,
        *,
        max_results: int,
        want_answer: bool,
        sources: list[str] | None = None,
        filters: SearchFilters | None = None,
    ) -> SearchResponse:
        now = time.monotonic()
        errors: list[str] = []
        skipped: list[SearchProvider] = []
        candidates = [p for p in self._providers if self._eligible(p, now)]
        if not candidates:
            # Every provider is cooling down; retry them all rather than failing
            # with "nothing eligible" — the user asked for a search now.
            candidates = list(self._providers)
        else:
            skipped = [p for p in self._providers if p not in candidates]
        for provider in candidates + skipped:
            try:
                if want_answer and isinstance(provider, AnswerSearchProvider):
                    # Only a provider with corpora is handed the narrowing; the
                    # DuckDuckGo fallback has none and answers the question as is.
                    response = await answer_with(
                        provider,
                        query,
                        max_results=max_results,
                        sources=sources
                        if getattr(provider, "sources", None) is not None
                        else None,
                        filters=filters,
                    )
                else:
                    results = await search_with(
                        provider, query, max_results=max_results, filters=filters
                    )
                    response = SearchResponse(
                        results=results, answer=None, provider_name=provider.name
                    )
            except Exception as exc:
                # Deliberately broader than SearchError. Every provider shipped
                # today funnels its failures into one, but the whole point of
                # this class is that one provider going wrong must not take the
                # chain down with it -- a stray ValueError from a future adapter
                # would otherwise silently void the fallback guarantee.
                # CancelledError derives from BaseException, so shutdown still
                # propagates.
                self._record_failure(provider, time.monotonic())
                errors.append(f"{provider.name}: {exc}")
                continue
            self._record_success(provider)
            return response
        raise SearchError("all search providers failed — " + "; ".join(errors))
