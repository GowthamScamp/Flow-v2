"""web_search answer-aware path: observation format, provenance, and caps."""

from __future__ import annotations

import asyncio

from app.search.base import SearchResponse, SearchResult
from app.tools.base import ToolContext
from app.tools.research.notes import NotesStore
from app.tools.research.web_search import WebSearchTool


class _PlainProvider:
    name = "plain"

    async def search(self, query: str, *, max_results: int = 5):
        return [
            SearchResult(
                title="Alpha", url="https://a.example/1", snippet="alpha snippet"
            ),
            SearchResult(
                title="Beta", url="https://b.example/2", snippet="beta snippet"
            ),
        ]


class _AnswerProvider(_PlainProvider):
    name = "perplexica"

    def __init__(self, answer: str | None = "The synthesized answer.") -> None:
        self.answer = answer

    async def search_with_answer(self, query: str, *, max_results: int = 5):
        return SearchResponse(
            results=await self.search(query, max_results=max_results),
            answer=self.answer,
            provider_name=self.name,
        )


def test_plain_provider_output_lists_ranked_labelled_results():
    ctx = ToolContext(search_provider=_PlainProvider(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert result.ok
    # Ranked by relevance, authority and recency, each labelled with its
    # authority class (spec 7.6); equal results keep the engine's order.
    assert result.output == (
        "1. Alpha\n   https://a.example/1\n   [web] alpha snippet\n"
        "2. Beta\n   https://b.example/2\n   [web] beta snippet"
    )
    # Plain results are never registered — fetch_page stays the provenance gate.
    assert ctx.notes.sources() == []


def test_answer_provider_with_none_answer_matches_plain_format():
    ctx = ToolContext(search_provider=_AnswerProvider(answer=None), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert result.ok
    assert result.output.startswith("1. Alpha")
    assert ctx.notes.sources() == []


def test_answer_registers_sources_and_labels_lead():
    notes = NotesStore()
    notes.begin_run()
    persisted: list[tuple[str, str]] = []

    async def persist(source, content_type):
        persisted.append((source.url, content_type))

    ctx = ToolContext(
        search_provider=_AnswerProvider(), notes=notes, persist_source=persist
    )
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert result.ok
    assert "Synthesized answer (provider: perplexica" in result.output
    assert "verify load-bearing claims with fetch_page" in result.output
    assert "The synthesized answer." in result.output
    assert "[s1] Alpha — https://a.example/1" in result.output
    assert "[s2] Beta — https://b.example/2" in result.output
    assert [s.url for s in notes.run_sources()] == [
        "https://a.example/1",
        "https://b.example/2",
    ]
    assert persisted == [
        ("https://a.example/1", "text/html"),
        ("https://b.example/2", "text/html"),
    ]


def test_answer_respects_max_sources_cap():
    notes = NotesStore()
    notes.begin_run()
    notes.register_source("https://already.example", "existing content")
    ctx = ToolContext(search_provider=_AnswerProvider(), notes=notes, max_sources=2)
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert result.ok
    # One slot left: the first result registers, the second is listed unregistered.
    assert "[s2] Alpha — https://a.example/1" in result.output
    assert "[unregistered] Beta — https://b.example/2" in result.output
    assert len(notes.run_sources()) == 2


def test_fetch_page_replaces_snippet_content_in_place():
    notes = NotesStore()
    notes.begin_run()
    ctx = ToolContext(search_provider=_AnswerProvider(), notes=notes)
    asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    snippet_source = notes.source_for("https://a.example/1")
    assert snippet_source.content == "alpha snippet"
    full = notes.register_source(
        "https://a.example/1", "the full fetched page body", title="Alpha"
    )
    assert full.id == snippet_source.id
    assert (
        notes.source_for("https://a.example/1").content == "the full fetched page body"
    )


def test_search_error_is_failure_observation():
    class _Broken:
        name = "broken"

        async def search(self, query: str, *, max_results: int = 5):
            raise RuntimeError("boom")

    ctx = ToolContext(search_provider=_Broken(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert not result.ok
    assert "search failed" in result.error


# -- per-question source scoping --------------------------------------------


class _ScopedProvider(_PlainProvider):
    """Records the sources each call asked for."""

    name = "perplexica"

    def __init__(self, configured=("web", "academic")) -> None:
        self.configured = list(configured)
        self.asked: list[list[str] | None] = []

    @property
    def sources(self) -> list[str]:
        return list(self.configured)

    async def search_with_answer(
        self, query: str, *, max_results: int = 5, sources=None
    ):
        self.asked.append(list(sources) if sources is not None else None)
        return SearchResponse(
            results=await self.search(query, max_results=max_results),
            answer="answer",
            provider_name=self.name,
        )


def test_no_sources_argument_leaves_the_profile_in_charge():
    provider = _ScopedProvider()
    ctx = ToolContext(search_provider=provider, notes=NotesStore())
    asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))

    assert provider.asked == [None]


def test_a_sub_question_can_narrow_to_one_corpus():
    provider = _ScopedProvider()
    ctx = ToolContext(search_provider=provider, notes=NotesStore())
    asyncio.run(WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx))

    assert provider.asked == [["academic"]]


def test_the_model_cannot_widen_beyond_what_the_user_configured():
    """Scoping narrows; it never overrides the user's own decision.

    The profile's source list is a deliberate setting. A model asking for a
    corpus the user did not enable must be refused rather than quietly served,
    or the setting is advisory only.
    """

    provider = _ScopedProvider(configured=("web",))
    ctx = ToolContext(search_provider=provider, notes=NotesStore())
    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx)
    )

    assert not result.ok
    assert "academic" in result.error
    assert provider.asked == []


def test_an_unknown_source_is_refused_without_a_request():
    provider = _ScopedProvider()
    ctx = ToolContext(search_provider=provider, notes=NotesStore())
    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["telepathy"]}, ctx)
    )

    assert not result.ok
    assert provider.asked == []


def test_scoping_is_ignored_by_a_provider_that_cannot_do_it():
    # Tavily, SearXNG and DuckDuckGo have no corpus concept. Asking them to
    # scope must not fail the search; it simply has no effect.
    ctx = ToolContext(search_provider=_PlainProvider(), notes=NotesStore())
    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx)
    )

    assert result.ok


# -- scoping through the default fallback chain --------------------------------
#
# Research wraps the selected profile in a DuckDuckGo fallback by default. The
# wrapper exposed no `sources`, so the tool concluded the provider had no corpus
# concept: a narrowing was silently dropped, and a request for a corpus the
# user never enabled was not refused either. Scoping only worked with the
# fallback switched off.


def _chain(primary):
    from app.search.fallback import FallbackSearchProvider

    return FallbackSearchProvider([primary, _PlainProvider()], cooldown_seconds=60)


def test_narrowing_reaches_perplexica_through_the_fallback_chain():
    provider = _ScopedProvider()
    ctx = ToolContext(search_provider=_chain(provider), notes=NotesStore())

    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx)
    )

    assert result.ok, result.error
    assert provider.asked == [["academic"]]


def test_the_fallback_chain_still_refuses_an_unconfigured_corpus():
    provider = _ScopedProvider(configured=("web",))
    ctx = ToolContext(search_provider=_chain(provider), notes=NotesStore())

    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx)
    )

    assert not result.ok
    assert "academic" in result.error
    assert provider.asked == []


def test_a_fallback_without_corpora_still_answers_a_scoped_question():
    class _Failing(_ScopedProvider):
        async def search_with_answer(self, query, *, max_results=5, sources=None):
            self.asked.append(list(sources) if sources is not None else None)
            raise RuntimeError("perplexica is down")

    provider = _Failing()
    ctx = ToolContext(search_provider=_chain(provider), notes=NotesStore())

    result = asyncio.run(
        WebSearchTool().execute({"query": "q", "sources": ["academic"]}, ctx)
    )

    # DuckDuckGo has no corpus concept; it answers without being handed one.
    assert result.ok, result.error
    assert provider.asked == [["academic"]]
