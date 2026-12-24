"""Source quality: URL identity, authority, recency and a combined rank.

Ranking prefers primary and authoritative sources (standards bodies,
government, journals, official documentation) and recent ones, then
relevance to the question. The classes are deliberately coarse -- they order
a short result list and label it for the reader, not decide truth.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from .text import words

Authority = Literal[
    "standard",
    "government",
    "academic",
    "official_docs",
    "reference",
    "news",
    "community",
    "unknown",
]

#: How much each class is trusted, 0..1.
AUTHORITY_WEIGHT: dict[str, float] = {
    "standard": 1.0,
    "government": 0.95,
    "academic": 0.9,
    "official_docs": 0.85,
    "reference": 0.7,
    "news": 0.6,
    "unknown": 0.45,
    "community": 0.35,
}

_STANDARDS = {
    "ietf.org",
    "rfc-editor.org",
    "w3.org",
    "whatwg.org",
    "iso.org",
    "ieee.org",
    "unicode.org",
    "ecma-international.org",
    "nist.gov",
}
_ACADEMIC = {
    "arxiv.org",
    "doi.org",
    "openalex.org",
    "semanticscholar.org",
    "pubmed.ncbi.nlm.nih.gov",
    "ncbi.nlm.nih.gov",
    "nature.com",
    "science.org",
    "sciencedirect.com",
    "springer.com",
    "link.springer.com",
    "wiley.com",
    "onlinelibrary.wiley.com",
    "acm.org",
    "dl.acm.org",
    "jstor.org",
    "plos.org",
    "biorxiv.org",
    "medrxiv.org",
    "ssrn.com",
    "researchgate.net",
    "thelancet.com",
    "nejm.org",
    "bmj.com",
    "cell.com",
    "pnas.org",
    "who.int",
}
_REFERENCE = {
    "wikipedia.org",
    "britannica.com",
    "wikidata.org",
    "merriam-webster.com",
    "oed.com",
}
_NEWS = {
    "reuters.com",
    "apnews.com",
    "bbc.co.uk",
    "bbc.com",
    "nytimes.com",
    "theguardian.com",
    "washingtonpost.com",
    "ft.com",
    "economist.com",
    "bloomberg.com",
    "wsj.com",
    "npr.org",
    "aljazeera.com",
    "thehindu.com",
    "arstechnica.com",
    "theverge.com",
    "wired.com",
}
_COMMUNITY = {
    "reddit.com",
    "stackoverflow.com",
    "stackexchange.com",
    "quora.com",
    "medium.com",
    "dev.to",
    "news.ycombinator.com",
    "twitter.com",
    "x.com",
    "facebook.com",
    "linkedin.com",
    "substack.com",
    "tumblr.com",
    "youtube.com",
}
_DOCS_HINTS = re.compile(
    r"(^|\.)(docs|developer|developers|learn|support|help|api|manual)\.|"
    r"readthedocs\.io$|\.github\.io$|^(docs|developer)\b"
)
_TRACKING = re.compile(r"^(utm_|fbclid$|gclid$|mc_cid$|mc_eid$|ref$|ref_src$)")


def host_of(url: str) -> str:
    try:
        host = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def _matches(host: str, domains: set[str]) -> bool:
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def normalize_url(url: str) -> str:
    """One spelling per document: lower-case host, no www, fragment or trackers.

    For telling pages apart only. The address a reader opens, or a page is read
    from, is ``plain_url``: a site can exist only at ``www.``, only over http,
    or only with its closing slash."""

    try:
        parts = urlsplit(url.strip())
        number = parts.port
    except ValueError:
        return url.strip()
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return url.strip()
    host = (parts.hostname or "").lower().removeprefix("www.")
    port = f":{number}" if number and number not in {80, 443} else ""
    query = urlencode(
        sorted(
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if not _TRACKING.match(key)
        )
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(("https", host + port, path, query, ""))


def plain_url(url: str) -> str:
    """The address as it was found, without trackers or a place in the page."""

    text = url.strip()
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return text
    query = "&".join(
        item
        for item in parts.query.split("&")
        if item and not _TRACKING.match(item.split("=", 1)[0])
    )
    # "#/docs/x" is the page itself on a site that routes in the browser.
    fragment = parts.fragment if parts.fragment.startswith(("/", "!")) else ""
    address = urlunsplit((parts.scheme, parts.netloc, parts.path, query, fragment))
    # A source is listed as <address>, so nothing in it may end that early.
    return re.sub(r"[\s<>]", lambda match: quote(match.group(0)), address)


def classify(url: str) -> Authority:
    host = host_of(url)
    if not host:
        return "unknown"
    if _matches(host, _STANDARDS):
        return "standard"
    if host.endswith(".gov") or ".gov." in host or host.endswith(".mil"):
        return "government"
    if host.endswith(".int") and not _matches(host, _ACADEMIC):
        return "government"
    if _matches(host, _ACADEMIC) or host.endswith(".edu") or ".ac." in host:
        return "academic"
    if _matches(host, _REFERENCE):
        return "reference"
    if _matches(host, _COMMUNITY):
        return "community"
    if _matches(host, _NEWS):
        return "news"
    if _DOCS_HINTS.search(host):
        return "official_docs"
    return "unknown"


def parse_date(value: str | None) -> datetime | None:
    """Best effort for the date formats metadata usually carries."""

    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        match = re.search(r"\b((?:19|20)\d{2})(?:-(\d{2}))?(?:-(\d{2}))?\b", text)
        if match is None:
            return None
        year, month, day = match.groups()
        try:
            return datetime(int(year), int(month or 1), int(day or 1), tzinfo=UTC)
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def recency_score(published: str | None, *, now: datetime | None = None) -> float:
    """1.0 for this year, decaying with a five-year half-life; 0.5 if unknown."""

    when = parse_date(published)
    if when is None:
        return 0.5
    current = now or datetime.now(UTC)
    years = max(0.0, (current - when).days / 365.25)
    return math.pow(0.5, years / 5.0)


def relevance_score(question: str, text: str) -> float:
    """Share of the question's words that appear in the text, 0..1."""

    wanted = set(words(question))
    if not wanted:
        return 0.0
    present = set(words(text))
    return len(wanted & present) / len(wanted)


@dataclass
class Ranked:
    url: str
    title: str
    snippet: str
    authority: Authority
    published: str | None
    score: float
    position: int


def rank(
    question: str,
    results: list[tuple[str, str, str, str | None]],
    *,
    now: datetime | None = None,
) -> list[Ranked]:
    """Order ``(url, title, snippet, published)`` results for a question.

    The search engine's own order still counts (it knows relevance best), so
    authority and recency adjust rather than replace it.
    """

    ranked: list[Ranked] = []
    seen: set[str] = set()
    for position, (url, title, snippet, published) in enumerate(results):
        key = normalize_url(url)
        if key in seen:
            continue
        seen.add(key)
        authority = classify(url)
        engine = 1.0 / (1.0 + position * 0.35)
        score = (
            0.4 * engine
            + 0.25 * relevance_score(question, f"{title} {snippet}")
            + 0.25 * AUTHORITY_WEIGHT[authority]
            + 0.1 * recency_score(published, now=now)
        )
        ranked.append(
            Ranked(url, title, snippet, authority, published, round(score, 4), position)
        )
    ranked.sort(key=lambda item: item.score, reverse=True)
    return ranked


AUTHORITY_LABEL: dict[str, str] = {
    "standard": "standards body",
    "government": "government",
    "academic": "academic",
    "official_docs": "official documentation",
    "reference": "reference work",
    "news": "news",
    "community": "community / forum",
    "unknown": "web",
}
