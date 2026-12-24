"""Key-free sources: arXiv, OpenAlex, Semantic Scholar and Wikipedia.

Each is a documented public API that needs no account. Requests carry the
research user agent and are paced per host (arXiv asks for three seconds
between calls; Semantic Scholar allows about one a second without a key).
OpenAlex allows only a small amount of use a day without a key since February
2026, so research goes on to arXiv when it refuses.
OpenAlex's "polite pool" asks for a contact address; none is sent -- the
owner's address must not leave the machine -- so requests use the common
pool.

Parsing lives in pure functions so recorded responses test it offline.
"""

from __future__ import annotations

import asyncio
import re
import xml.etree.ElementTree as ET
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from ..search.http_limits import SearchResponseTooLarge, request_bounded
from .web import USER_AGENT, HostPacer, current_policy

_TIMEOUT_S = 20.0
_MAX_BYTES = 3_000_000
_ATOM = "{http://www.w3.org/2005/Atom}"

ARXIV_API = "https://export.arxiv.org/api/query"
OPENALEX_API = "https://api.openalex.org/works"
SEMANTIC_SCHOLAR_API = "https://api.semanticscholar.org/graph/v1/paper/search"
WIKIPEDIA_SEARCH_API = "https://en.wikipedia.org/w/rest.php/v1/search/page"


class SourceUnavailable(Exception):
    """A key-free source could not answer; the message is safe to show."""


@dataclass
class Paper:
    title: str
    url: str
    abstract: str
    authors: list[str] = field(default_factory=list)
    published: str | None = None
    venue: str | None = None
    source: str = ""

    def as_document(self) -> str:
        """The text a note's excerpt is checked against."""

        header = [self.title]
        if self.authors:
            header.append("Authors: " + ", ".join(self.authors[:12]))
        if self.venue or self.published:
            header.append(
                " · ".join(part for part in (self.venue, self.published) if part)
            )
        return "\n".join(header) + "\n\nAbstract: " + (self.abstract or "(none)")


@dataclass
class Article:
    title: str
    url: str
    description: str
    excerpt: str


#: Builds the HTTP client; tests swap in a transport.
ClientFactory = Callable[[], httpx.AsyncClient]


def _default_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=_TIMEOUT_S, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    )


client_factory: ClientFactory = _default_client
_fallback_pacer = HostPacer()


async def _get(
    url: str, params: dict[str, Any], label: str, *, limited: str | None = None
) -> bytes:
    """The response's body; ``limited`` says what a refusal for use means here."""

    policy = current_policy()
    pacer = policy.pacer if policy is not None else _fallback_pacer
    await pacer.wait(url)
    try:
        async with asyncio.timeout(_TIMEOUT_S), client_factory() as client:
            response = await request_bounded(
                client,
                "GET",
                url,
                params=params,
                max_bytes=_MAX_BYTES,
                headers={"User-Agent": USER_AGENT},
            )
    except TimeoutError as exc:
        raise SourceUnavailable(f"{label} did not answer in time.") from exc
    except SearchResponseTooLarge as exc:
        raise SourceUnavailable(f"{label} sent an oversized response.") from exc
    except httpx.HTTPError as exc:
        raise SourceUnavailable(f"could not reach {label}: {exc}") from exc
    if response.status_code == 429:
        raise SourceUnavailable(
            limited or f"{label} is rate limiting requests; try again shortly."
        )
    if response.status_code != 200:
        raise SourceUnavailable(f"{label} returned HTTP {response.status_code}.")
    return response.body


def _rows(data: Any, key: str) -> list[dict[str, Any]]:
    """The records under ``key``; none when the reply has another shape."""

    rows = data.get(key) if isinstance(data, dict) else None
    return (
        [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    )


def _clean(text: str | None, limit: int = 4_000) -> str:
    return " ".join((text or "").split())[:limit]


# -- arXiv ---------------------------------------------------------------------


def parse_arxiv(body: bytes) -> list[Paper]:
    root = ET.fromstring(body)
    papers = []
    for entry in root.findall(f"{_ATOM}entry"):
        url = _clean(entry.findtext(f"{_ATOM}id"))
        if not url:
            continue
        papers.append(
            Paper(
                title=_clean(entry.findtext(f"{_ATOM}title"), 500),
                url=url.replace("http://", "https://", 1),
                abstract=_clean(entry.findtext(f"{_ATOM}summary")),
                authors=[
                    _clean(author.findtext(f"{_ATOM}name"), 200)
                    for author in entry.findall(f"{_ATOM}author")
                ],
                published=_clean(entry.findtext(f"{_ATOM}published"), 40)[:10] or None,
                venue="arXiv",
                source="arxiv",
            )
        )
    return papers


async def search_arxiv(
    query: str, limit: int = 5, since: datetime | None = None
) -> list[Paper]:
    search = f"all:{query}"
    if since is not None:
        # arXiv's submittedDate range: [YYYYMMDDHHMM TO YYYYMMDDHHMM], in GMT.
        now = datetime.now(UTC)
        search += (
            f" AND submittedDate:[{since.astimezone(UTC):%Y%m%d%H%M} "
            f"TO {now:%Y%m%d%H%M}]"
        )
    body = await _get(
        ARXIV_API,
        {"search_query": search, "start": 0, "max_results": limit},
        "arXiv",
    )
    try:
        return parse_arxiv(body)[:limit]
    except ET.ParseError as exc:
        raise SourceUnavailable("arXiv returned unreadable XML.") from exc


# -- OpenAlex ------------------------------------------------------------------


def _inverted_abstract(index: Any) -> str:
    if not isinstance(index, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for word, places in index.items():
        if isinstance(places, list):
            positions.extend((int(place), str(word)) for place in places)
    return " ".join(word for _, word in sorted(positions))


def parse_openalex(data: Any) -> list[Paper]:
    papers = []
    for work in _rows(data, "results"):
        doi = work.get("doi")
        location = work.get("primary_location") or {}
        landing = (
            location.get("landing_page_url") if isinstance(location, dict) else None
        )
        url = str(doi or landing or work.get("id") or "")
        if not url:
            continue
        source = location.get("source") if isinstance(location, dict) else None
        papers.append(
            Paper(
                title=_clean(work.get("display_name") or work.get("title"), 500),
                url=url,
                abstract=_clean(
                    _inverted_abstract(work.get("abstract_inverted_index"))
                ),
                authors=[
                    _clean(((item or {}).get("author") or {}).get("display_name"), 200)
                    for item in (work.get("authorships") or [])[:12]
                    if isinstance(item, dict)
                ],
                published=work.get("publication_date")
                or (
                    str(work["publication_year"])
                    if work.get("publication_year")
                    else None
                ),
                venue=_clean((source or {}).get("display_name"), 300) or None
                if isinstance(source, dict)
                else None,
                source="openalex",
            )
        )
    return papers


async def search_openalex(
    query: str, limit: int = 5, since: datetime | None = None
) -> list[Paper]:
    import json

    params: dict[str, Any] = {"search": query, "per-page": limit}
    if since is not None:
        params["filter"] = f"from_publication_date:{since:%Y-%m-%d}"
    body = await _get(
        OPENALEX_API,
        params,
        "OpenAlex",
        limited="OpenAlex allows only a little use a day without a key, and today's "
        "is used up. Search arXiv or Semantic Scholar instead.",
    )
    try:
        return parse_openalex(json.loads(body))[:limit]
    except ValueError as exc:
        raise SourceUnavailable("OpenAlex returned unreadable JSON.") from exc


# -- Semantic Scholar ----------------------------------------------------------


def parse_semantic_scholar(data: Any) -> list[Paper]:
    papers = []
    for item in _rows(data, "data"):
        external = item.get("externalIds") or {}
        doi = external.get("DOI") if isinstance(external, dict) else None
        url = f"https://doi.org/{doi}" if doi else str(item.get("url") or "")
        if not url:
            continue
        papers.append(
            Paper(
                title=_clean(item.get("title"), 500),
                url=url,
                abstract=_clean(item.get("abstract")),
                authors=[
                    _clean((author or {}).get("name"), 200)
                    for author in (item.get("authors") or [])[:12]
                    if isinstance(author, dict)
                ],
                published=item.get("publicationDate")
                or (str(item["year"]) if item.get("year") else None),
                venue=_clean(item.get("venue"), 300) or None,
                source="semantic_scholar",
            )
        )
    return papers


async def search_semantic_scholar(
    query: str, limit: int = 5, since: datetime | None = None
) -> list[Paper]:
    import json

    params: dict[str, Any] = {
        "query": query,
        "limit": limit,
        "fields": "title,abstract,year,authors,venue,url,publicationDate,externalIds",
    }
    if since is not None:
        # Whole years ("2025-"); the caller drops papers dated before ``since``.
        params["year"] = f"{since.year}-"
    body = await _get(SEMANTIC_SCHOLAR_API, params, "Semantic Scholar")
    try:
        return parse_semantic_scholar(json.loads(body))[:limit]
    except ValueError as exc:
        raise SourceUnavailable("Semantic Scholar returned unreadable JSON.") from exc


# -- Wikipedia -----------------------------------------------------------------

_TAGS = re.compile(r"<[^>]+>")


def parse_wikipedia_search(data: Any) -> list[Article]:
    articles = []
    for page in _rows(data, "pages"):
        if not page.get("key"):
            continue
        key = str(page["key"])
        articles.append(
            Article(
                title=_clean(page.get("title"), 300),
                url=f"https://en.wikipedia.org/wiki/{quote(key)}",
                description=_clean(page.get("description"), 300),
                excerpt=_clean(_TAGS.sub("", str(page.get("excerpt") or "")), 500),
            )
        )
    return articles


async def search_wikipedia(query: str, limit: int = 5) -> list[Article]:
    import json

    body = await _get(WIKIPEDIA_SEARCH_API, {"q": query, "limit": limit}, "Wikipedia")
    try:
        return parse_wikipedia_search(json.loads(body))[:limit]
    except ValueError as exc:
        raise SourceUnavailable("Wikipedia returned unreadable JSON.") from exc


#: ``(query, limit, published since)`` to papers.
PaperSearch = Callable[[str, int, datetime | None], Awaitable[list[Paper]]]

PAPER_SOURCES: dict[str, PaperSearch] = {
    "openalex": search_openalex,
    "arxiv": search_arxiv,
    "semantic_scholar": search_semantic_scholar,
}
