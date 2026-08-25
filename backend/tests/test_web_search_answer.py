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
            SearchResult(title="Alpha", url="https://a.example/1", snippet="alpha snippet"),
            SearchResult(title="Beta", url="https://b.example/2", snippet="beta snippet"),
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


def test_plain_provider_output_format_unchanged():
    ctx = ToolContext(search_provider=_PlainProvider(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert result.ok
    assert result.output == (
        "1. Alpha\n   https://a.example/1\n   alpha snippet\n"
        "2. Beta\n   https://b.example/2\n   beta snippet"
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
    assert notes.source_for("https://a.example/1").content == "the full fetched page body"


def test_search_error_is_failure_observation():
    class _Broken:
        name = "broken"

        async def search(self, query: str, *, max_results: int = 5):
            raise RuntimeError("boom")

    ctx = ToolContext(search_provider=_Broken(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert not result.ok
    assert "search failed" in result.error
