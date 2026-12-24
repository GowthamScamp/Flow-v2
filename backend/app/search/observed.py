"""Report a configured search profile's health from real use.

A profile's health used to change only when the user pressed Test, so a
profile that had answered a hundred research questions still read "Unknown"
(B-046). ``observe_search_health`` wraps the profile's adapter and reports the
outcome of every query to an observer, which decides what is worth keeping.

The wrapper is transparent: same name, same results and errors. Cancellation is
not an outcome and is not reported.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from .base import SearchFilters, SearchProvider, SearchResult, search_with

#: Called with ``(healthy, error)`` after each query the wrapped adapter served
#: or failed.
HealthObserver = Callable[[bool, str | None], Awaitable[None]]

_log = logging.getLogger(__name__)


class ObservedSearchProvider:
    def __init__(self, inner: SearchProvider, observer: HealthObserver) -> None:
        self.inner = inner
        self._observer = observer

    @property
    def name(self) -> str:
        return self.inner.name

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
            await self._report(False, str(exc))
            raise
        await self._report(True, None)
        return results

    async def _report(self, healthy: bool, error: str | None) -> None:
        """A note about the profile: failing to keep it is not a failed search."""

        try:
            await self._observer(healthy, error)
        except Exception:
            _log.warning("Could not record search health", exc_info=True)


def observe_search_health(
    provider: SearchProvider, observer: HealthObserver
) -> ObservedSearchProvider:
    return ObservedSearchProvider(provider, observer)


def unwrap_observed(provider: SearchProvider) -> SearchProvider:
    """The adapter beneath any observation, for checks on its concrete type."""

    return provider.inner if isinstance(provider, ObservedSearchProvider) else provider
