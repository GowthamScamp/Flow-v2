"""What a research run may read: the user's site and date rules for one run.

A run can be limited to some sites, prefer others, never use some, and keep
to recent material. The rules go to the search engines as filters where they
take them, and are enforced again here on every result and every page fetch,
so an engine that ignores a filter cannot let a source through. Sources the
user supplied themselves (their files, links they pasted) are their own
choice and are not held to the rules.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, cast
from urllib.parse import urlsplit

from ..search.base import RECENCY_DAYS, Recency, SearchFilters, SearchResult
from .quality import host_of, parse_date

#: Sites one list may name.
MAX_DOMAINS = 20
_LABEL = re.compile(r"^(?!-)[a-z0-9-]{1,63}(?<!-)$")
_RECENCY_PHRASE = {
    "day": "the past day",
    "week": "the past week",
    "month": "the past month",
    "year": "the past year",
}


def normalize_domain(value: str) -> str | None:
    """``example.com`` from ``https://www.example.com/docs``, ``*.example.com``
    or ``Example.com``; None for anything that is not a host name."""

    text = value.strip().lower()
    if not text:
        return None
    if "://" in text:
        try:
            text = urlsplit(text).hostname or ""
        except ValueError:
            return None
    else:
        text = text.split("/", 1)[0].split(":", 1)[0]
    text = text.removeprefix("*.").removeprefix("www.").rstrip(".")
    labels = text.split(".")
    if len(text) > 253 or len(labels) < 2:
        return None
    if not all(_LABEL.match(label) for label in labels):
        return None
    return text


def _domains(values: Iterable[str]) -> tuple[str, ...]:
    found: list[str] = []
    for value in values:
        domain = normalize_domain(value)
        if domain and domain not in found:
            found.append(domain)
    return tuple(found[:MAX_DOMAINS])


def _on(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


@dataclass(frozen=True)
class SourcePolicy:
    only: tuple[str, ...] = ()
    prefer: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    recency: Recency | None = None

    @classmethod
    def build(
        cls,
        *,
        only: Iterable[str] = (),
        prefer: Iterable[str] = (),
        exclude: Iterable[str] = (),
        recency: str | None = None,
    ) -> SourcePolicy:
        excluded = _domains(exclude)
        return cls(
            only=tuple(domain for domain in _domains(only) if domain not in excluded),
            prefer=tuple(
                domain for domain in _domains(prefer) if domain not in excluded
            ),
            exclude=excluded,
            recency=cast(Recency, recency) if recency in RECENCY_DAYS else None,
        )

    @property
    def active(self) -> bool:
        return bool(self.only or self.prefer or self.exclude or self.recency)

    def filters(self) -> SearchFilters:
        return SearchFilters(
            recency=self.recency,
            only_domains=self.only,
            prefer_domains=self.prefer,
            exclude_domains=self.exclude,
        )

    def refusal(self, url: str) -> str | None:
        """Why ``url`` may not be read in this run, or None when it may."""

        host = host_of(url)
        if not host:
            return None
        if _on(host, self.exclude):
            return (
                f"{host} is excluded from this research run's sources; "
                "find the fact elsewhere."
            )
        if self.only and not _on(host, self.only):
            return (
                f"this research run reads only {', '.join(self.only)}, and {host} "
                "is not one of them; search within those sites instead."
            )
        return None

    def preferred(self, url: str) -> bool:
        return bool(self.prefer) and _on(host_of(url), self.prefer)

    def too_old(self, published: str | None, *, now: datetime | None = None) -> bool:
        """Dated before the recency window; an undated source is not refused."""

        since = self.filters().since(now)
        when = parse_date(published)
        return since is not None and when is not None and when < since

    def keep(self, results: list[SearchResult]) -> tuple[list[SearchResult], int]:
        """The results the rules allow, preferred sites first, and how many
        were left out."""

        kept = [
            result
            for result in results
            if self.refusal(result.url) is None and not self.too_old(result.published)
        ]
        kept.sort(key=lambda result: not self.preferred(result.url))
        return kept, len(results) - len(kept)

    def instructions(self) -> str:
        """The rules as instructions, for the planner and the workers."""

        parts: list[str] = []
        if self.only:
            parts.append(f"Use only these sites: {', '.join(self.only)}.")
        if self.prefer:
            parts.append(f"Prefer these sites: {', '.join(self.prefer)}.")
        if self.exclude:
            parts.append(f"Never use: {', '.join(self.exclude)}.")
        if self.recency:
            parts.append(
                f"Use only material from {_RECENCY_PHRASE[self.recency]}; "
                "check each source's date."
            )
        return " ".join(parts)

    def describe(self) -> str:
        """The rules as they applied, for the report's Limitations."""

        parts: list[str] = []
        if self.only:
            parts.append(f"Only these sites were used: {', '.join(self.only)}.")
        if self.prefer:
            parts.append(f"These sites were preferred: {', '.join(self.prefer)}.")
        if self.exclude:
            parts.append(f"These sites were never used: {', '.join(self.exclude)}.")
        if self.recency:
            parts.append(
                f"Only material from {_RECENCY_PHRASE[self.recency]} was used "
                "where its date was known."
            )
        return " ".join(parts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "only": list(self.only),
            "prefer": list(self.prefer),
            "exclude": list(self.exclude),
            "recency": self.recency,
        }

    @classmethod
    def from_dict(cls, data: Any) -> SourcePolicy:
        if not isinstance(data, dict):
            return cls()

        def listed(key: str) -> list[str]:
            value = data.get(key)
            return [str(item) for item in value] if isinstance(value, list) else []

        recency = data.get("recency")
        return cls.build(
            only=listed("only"),
            prefer=listed("prefer"),
            exclude=listed("exclude"),
            recency=recency if isinstance(recency, str) else None,
        )
