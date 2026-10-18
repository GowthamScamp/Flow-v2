"""Report a configured search profile's health from real use.

A profile's health used to change only when the user pressed Test, so a
profile that had answered a hundred research questions still read "Unknown"
(B-046). ``observe_search_health`` wraps the profile's adapter and reports the
outcome of every query to an observer, which decides what is worth keeping.

The wrapper is transparent: same name, same corpora, same answer capability,
same results and errors. Cancellation is not an outcome and is not reported.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from .base import (
    AnswerSearchProvider,
    SearchFilters,
    SearchProvider,
    SearchResponse,
    SearchResult,
    answer_with,
    search_with,
)

#: Called with ``(healthy, error)`` after each query the wrapped adapter served
#: or failed.
HealthObserver = Callable[[bool, str | None], Awaitable[None]]


class ObservedSearchProvider:
    def __init__(self, inner: SearchProvider, observer: HealthObserver) -> None:
        self.inner = inner
        self._observer = observer

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def sources(self) -> list[str] | None:
        configured = getattr(self.inner, "sources", None)
        return None if configured is None else list(configured)

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        try:
            results = await search_with(
                self.inner, query, max_results=max_results, filters=filters
            )
        except Exception as exc:
            await self._observer(False, str(exc))
            raise
        await self._observer(True, None)
        return results


class ObservedAnswerSearchProvider(ObservedSearchProvider):
    """The variant for answer-capable engines, so feature detection still works."""

    def __init__(self, inner: AnswerSearchProvider, observer: HealthObserver) -> None:
        super().__init__(inner, observer)
        self._answering = inner

    async def search_with_answer(
        self,
        query: str,
        *,
        max_results: int = 5,
        sources: list[str] | None = None,
        filters: SearchFilters | None = None,
    ) -> SearchResponse:
        try:
            response = await answer_with(
                self._answering,
                query,
                max_results=max_results,
                sources=sources,
                filters=filters,
            )
        except Exception as exc:
            await self._observer(False, str(exc))
            raise
        await self._observer(True, None)
        return response


def observe_search_health(
    provider: SearchProvider, observer: HealthObserver
) -> ObservedSearchProvider:
    if isinstance(provider, AnswerSearchProvider):
        return ObservedAnswerSearchProvider(provider, observer)
    return ObservedSearchProvider(provider, observer)


def unwrap_observed(provider: SearchProvider) -> SearchProvider:
    """The adapter beneath any observation, for checks on its concrete type."""

    return provider.inner if isinstance(provider, ObservedSearchProvider) else provider
