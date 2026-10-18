"""
A content-serving search provider for offline, end-to-end research runs.

The plain ``MockSearchProvider`` returns labelled placeholder *results* but no
page bodies, so ``fetch_page`` on one of its URLs would hit the real network. A
``ResearchCorpus`` closes that gap: it holds both the search hits for a query and
the HTML for each of their URLs, and ``CorpusSearchProvider`` serves the hits
from it. Paired with the corpus's ``fetcher`` (wired onto ``ToolContext`` so
``fetch_page`` reads pages from the same corpus), the whole research workflow —
search → read the full page → note → synthesize → cite — runs with **no network
and no keys**. It's the research analog of the scripted mock LLM: canned data
that exercises the real pipeline, never mistaken for live sources.

The real path (Tavily + httpx) is untouched; a corpus is only used by the
research demo and the end-to-end test.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .base import SearchFilters, SearchProvider, SearchResult


@dataclass
class CorpusPage:
    """One canned page: what search returns for it, plus the HTML fetch serves."""

    title: str
    url: str
    snippet: str
    html: str

    def as_result(self) -> SearchResult:
        return SearchResult(title=self.title, url=self.url, snippet=self.snippet)


@dataclass
class ResearchCorpus:
    """A tiny offline "web": queries → ranked pages, and url → page for fetching.

    ``add(query, pages)`` registers the hits a query returns (first match wins on
    a case-insensitive substring, so the model's phrasing need not be exact), and
    every page's URL becomes fetchable via :meth:`fetch`.
    """

    _by_query: list[tuple[str, list[CorpusPage]]] = field(default_factory=list)
    _by_url: dict[str, CorpusPage] = field(default_factory=dict)

    def add(self, query: str, pages: list[CorpusPage]) -> ResearchCorpus:
        self._by_query.append((query.lower(), pages))
        for page in pages:
            self._by_url[page.url] = page
        return self

    def results_for(self, query: str, max_results: int) -> list[CorpusPage]:
        # Score every registered query by keyword overlap and return the best
        # match's pages. Scoring (not first-hit) matters when several entries share
        # words: "where is the Mona Lisa displayed" and "who painted the Mona Lisa"
        # both contain "mona"/"lisa", so the distinguishing word ("displayed" vs
        # "painted") must break the tie toward the right page.
        q = _keywords(query)
        best_score, best_pages = 0, None
        for registered, pages in self._by_query:
            score = len(q & _keywords(registered))
            if score > best_score:
                best_score, best_pages = score, pages
        if best_pages is None:
            return []
        return best_pages[:max_results]

    async def fetch(self, url: str) -> tuple[str, str]:
        """Return (body, content_type) for a URL in the corpus, or a 404-ish page."""
        page = self._by_url.get(url)
        if page is None:
            return (f"<html><body><p>Not found: {url}</p></body></html>", "text/html")
        return (page.html, "text/html")


_STOPWORDS = {
    "the",
    "who",
    "what",
    "where",
    "when",
    "and",
    "is",
    "are",
    "a",
    "an",
    "of",
    "in",
    "on",
    "to",
    "for",
    "was",
    "were",
    "did",
    "does",
    "do",
    "it",
}


def _keywords(text: str) -> set[str]:
    """Meaningful lowercase words in a query (stopwords and tiny words dropped)."""
    return {w for w in text.lower().split() if w not in _STOPWORDS and len(w) > 2}


class CorpusSearchProvider(SearchProvider):
    """A ``SearchProvider`` backed by a :class:`ResearchCorpus` (offline)."""

    name = "corpus"

    def __init__(self, corpus: ResearchCorpus) -> None:
        self._corpus = corpus

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        del filters  # an offline corpus has nothing to scope; the caller filters
        pages = self._corpus.results_for(query, max_results)
        if not pages:
            # No canned hits for this query — return nothing (the tool reports it).
            return []
        return [p.as_result() for p in pages]


def mona_lisa_corpus() -> ResearchCorpus:
    """A two-source corpus for the demo/e2e question: who painted the Mona Lisa,
    and where is it displayed? Enough for a genuine multi-source, cited report."""
    painter = CorpusPage(
        title="Mona Lisa — the painter and the sitter",
        url="https://corpus.example/mona-lisa/painter",
        snippet=(
            "The Mona Lisa was painted by Leonardo da Vinci in the early 16th century."
        ),
        html=(
            "<html><head><title>Mona Lisa: the painter</title></head><body>"
            "<nav>site menu</nav>"
            "<h1>The painter of the Mona Lisa</h1>"
            "<p>The Mona Lisa is a portrait painted by the Italian Renaissance artist "
            "Leonardo da Vinci. Art historians date "
            "the work to between 1503 and 1519.</p>"
            "<p>The sitter is generally identified as Lisa Gherardini, the wife of a "
            "Florentine merchant, which is the source of the painting's name.</p>"
            "<footer>copyright</footer></body></html>"
        ),
    )
    location = CorpusPage(
        title="Where the Mona Lisa is displayed",
        url="https://corpus.example/mona-lisa/location",
        snippet="The Mona Lisa hangs in the Louvre Museum in Paris, France.",
        html=(
            "<html><head><title>Mona Lisa: location</title></head><body>"
            "<script>track();</script>"
            "<h1>Where to see the Mona Lisa</h1>"
            "<p>The Mona Lisa is on permanent display at the Louvre Museum in Paris, "
            "France, where it is protected behind bulletproof glass.</p>"
            "<p>It is among the most visited "
            "artworks in the world, drawing millions "
            "of "
            "visitors to the Louvre each year.</p>"
            "</body></html>"
        ),
    )
    corpus = ResearchCorpus()
    corpus.add("who painted the mona lisa artist", [painter])
    corpus.add("where is the mona lisa displayed located museum louvre", [location])
    return corpus
