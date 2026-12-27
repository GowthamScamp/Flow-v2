"""S2/D3: the web gate and the ranking, without a model.

Canonicalize every address, drop duplicates (the same page under two
addresses, or the same text on two sites), sort sources into tiers, drop what
is older than the question's freshness window, keep at most two per domain,
then rank with a cross-encoder -- or, until that model is on disk, with the
lexical, authority and recency score research has always used.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol

from .quality import (
    classify,
    host_of,
    normalize_url,
    parse_date,
    plain_url,
    recency_score,
)
from .quality import relevance_score as lexical_relevance

_log = logging.getLogger(__name__)

Tier = Literal["T1", "T2", "T3"]
Origin = Literal["web", "paper", "library", "user"]

#: Primary sources: standards, government, academic work, official
#: documentation and code repositories.
_T1 = frozenset({"standard", "government", "academic", "official_docs"})
_T2 = frozenset({"reference", "news"})
_REPOSITORIES = frozenset({"github.com", "gitlab.com", "codeberg.org", "bitbucket.org"})
TIER_WEIGHT: dict[str, float] = {"T1": 1.0, "T2": 0.7, "T3": 0.4}
TIER_LABEL: dict[str, str] = {
    "T1": "primary source",
    "T2": "reference or established news",
    "T3": "other",
}


def tier_of(url: str) -> Tier:
    host = host_of(url)
    if host in _REPOSITORIES or any(
        host.endswith("." + item) for item in _REPOSITORIES
    ):
        return "T1"
    authority = classify(url)
    if authority in _T1:
        return "T1"
    if authority in _T2:
        return "T2"
    return "T3"


@dataclass
class Candidate:
    """A page the search found: its address, and the text that came with it."""

    url: str
    title: str
    #: Snippet or content chunks (Tavily), an abstract (papers), a passage.
    text: str
    published: str | None = None
    origin: Origin = "web"
    #: The query that found it, and where the engine ranked it there.
    query: str = ""
    engine_rank: int = 0
    tier: Tier = "T3"
    score: float = 0.0
    #: Filled in by extraction (Tavily extract, or a local read).
    extracted: str = ""

    @property
    def host(self) -> str:
        return host_of(self.url)

    @property
    def best_text(self) -> str:
        return self.extracted or self.text


@dataclass
class Rejected:
    url: str
    reason: str


@dataclass
class GateResult:
    kept: list[Candidate]
    rejected: list[Rejected] = field(default_factory=list)
    #: "cross-encoder" or "lexical": which ranking ran.
    ranking: str = "lexical"


class Reranker(Protocol):
    @property
    def ready(self) -> bool: ...

    async def scores(self, query: str, documents: list[str]) -> list[float] | None: ...


#: Letters of any script: two Chinese pages that share only a year are two pages.
_FINGERPRINT = re.compile(r"[^\W_]+")


def _fingerprint(text: str) -> str:
    return " ".join(_FINGERPRINT.findall(text.lower()))[:240]


#: Fewer sources than this inside the freshness window, and the newest older
#: ones are kept too.
_FRESH_FLOOR = 3


def _too_old(
    published: str | None, freshness_days: float | None, now: datetime
) -> bool:
    if freshness_days is None:
        return False
    when = parse_date(published)
    if when is None:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return when < now - timedelta(days=freshness_days)


async def gate(
    question: str,
    candidates: list[Candidate],
    *,
    keep: int,
    freshness_days: float | None,
    reranker: Reranker | None,
    per_domain: int = 2,
    now: datetime | None = None,
) -> GateResult:
    moment = now or datetime.now(UTC)
    rejected: list[Rejected] = []
    seen_urls: set[str] = set()
    seen_text: set[str] = set()
    unique: list[Candidate] = []
    stale: list[Candidate] = []
    for item in candidates:
        key = normalize_url(item.url)
        if not key.startswith(("http://", "https://")) and item.origin != "user":
            rejected.append(Rejected(item.url, "not a web address"))
            continue
        if key in seen_urls:
            continue
        stamp = _fingerprint(f"{item.title} {item.text[:400]}")
        if stamp and stamp in seen_text:
            rejected.append(Rejected(item.url, "the same text as another result"))
            continue
        if not item.text.strip():
            rejected.append(Rejected(item.url, "no text to read"))
            continue
        seen_urls.add(key)
        if stamp:
            seen_text.add(stamp)
        if item.origin != "user":
            item.url = plain_url(item.url)
        item.tier = tier_of(key)
        # What the user gave is not for a rule to drop (ADR-034).
        if item.origin != "user" and _too_old(item.published, freshness_days, moment):
            stale.append(item)
            continue
        unique.append(item)
    # Freshness narrows the sources but never empties them: with too few
    # inside the window, the newest older ones still count, so the answer is
    # dated rather than missing (a "latest version" can be months old).
    stale.sort(key=lambda item: item.published or "", reverse=True)
    revive = max(0, _FRESH_FLOOR - len(unique))
    unique.extend(stale[:revive])
    rejected.extend(
        Rejected(item.url, f"older than the question allows ({item.published})")
        for item in stale[revive:]
    )

    ranking = "lexical"
    relevance: list[float] | None = None
    if reranker is not None and reranker.ready and unique:
        relevance = await reranker.scores(
            question, [f"{item.title}. {item.text[:1_500]}" for item in unique]
        )
        if relevance is not None:
            ranking = "cross-encoder"
    for index, item in enumerate(unique):
        if relevance is not None:
            fit = relevance[index]
        else:
            engine = 1.0 / (1.0 + item.engine_rank * 0.35)
            fit = 0.5 * engine + 0.5 * lexical_relevance(
                question, f"{item.title} {item.text}"
            )
        item.score = round(
            0.7 * fit
            + 0.2 * TIER_WEIGHT[item.tier]
            + 0.1 * recency_score(item.published, now=moment),
            4,
        )
    # The user's own files and links come first, all of them: a cover page or an old
    # date scores low, and pages the search found took their places (B-316).
    unique.sort(key=lambda item: (item.origin == "user", item.score), reverse=True)

    kept: list[Candidate] = []
    per_host: dict[str, int] = {}
    for item in unique:
        host = item.host
        if per_host.get(host, 0) >= per_domain and item.origin != "user":
            rejected.append(
                Rejected(item.url, f"more than {per_domain} results from {host}")
            )
            continue
        if len(kept) >= keep and item.origin != "user":
            rejected.append(Rejected(item.url, "ranked below the sources kept"))
            continue
        per_host[host] = per_host.get(host, 0) + 1
        kept.append(item)
    return GateResult(kept, rejected, ranking)


# -- the cross-encoder ---------------------------------------------------------

RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"


def reranker_enabled() -> bool:
    """Off in the test suite (no download), and for anyone who sets it off."""

    return os.environ.get("FLOW_RESEARCH_RERANKER", "1").strip() not in {
        "0",
        "false",
        "off",
    }


class CrossEncoderReranker:
    """FastEmbed's ms-marco MiniLM cross-encoder, loaded once, in a thread.

    The first load downloads the model (about 80 MB) into the same cache as
    the embedding model. A run never waits for that: until it is ready the
    gate ranks lexically.
    """

    def __init__(self, model_name: str = RERANK_MODEL) -> None:
        self._model_name = model_name
        self._encoder: object | None = None
        self._lock = threading.Lock()
        self._loading: asyncio.Task[None] | None = None
        self.error: str | None = None

    @property
    def ready(self) -> bool:
        return self._encoder is not None

    def _load(self) -> None:
        with self._lock:
            if self._encoder is not None:
                return
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            from ..memory.vector import model_cache_dir

            self._encoder = TextCrossEncoder(
                model_name=self._model_name, cache_dir=str(model_cache_dir())
            )

    def warm(self) -> None:
        """Start loading in the background, once; safe to call often."""

        if self._encoder is not None or not reranker_enabled():
            return
        if self._loading is not None and not self._loading.done():
            return

        async def load() -> None:
            try:
                await asyncio.to_thread(self._load)
                self.error = None
            except Exception as exc:
                # Ranking falls back to the lexical score; say why in the log.
                self.error = str(exc)[:300]
                _log.warning("Research reranker unavailable", exc_info=True)

        self._loading = asyncio.get_running_loop().create_task(load())

    def _score(self, query: str, documents: list[str]) -> list[float]:
        encoder = self._encoder
        rerank = getattr(encoder, "rerank", None)
        if rerank is None:
            raise RuntimeError("the cross-encoder is not loaded")
        raw = [float(value) for value in rerank(query, documents)]
        # Logits to 0..1, so they mix with the tier and recency weights.
        return [1.0 / (1.0 + math.exp(-value)) for value in raw]

    async def scores(self, query: str, documents: list[str]) -> list[float] | None:
        if self._encoder is None or not documents:
            return None
        try:
            return await asyncio.to_thread(self._score, query, documents)
        except Exception:
            _log.warning("Research reranking failed; ranking lexically", exc_info=True)
            return None


_shared: CrossEncoderReranker | None = None


def shared_reranker() -> CrossEncoderReranker:
    global _shared
    if _shared is None:
        _shared = CrossEncoderReranker()
    return _shared


__all__ = [
    "RERANK_MODEL",
    "TIER_LABEL",
    "Candidate",
    "CrossEncoderReranker",
    "GateResult",
    "Rejected",
    "Reranker",
    "Tier",
    "gate",
    "reranker_enabled",
    "shared_reranker",
    "tier_of",
]
