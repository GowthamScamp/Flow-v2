"""web_search: ranked, labelled results that are leads, never evidence."""

from __future__ import annotations

import asyncio

from app.search.base import SearchResult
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
    # Results are never registered — fetch_page stays the provenance gate.
    assert ctx.notes.sources() == []


def test_the_tool_offers_no_corpus_scoping():
    """Only Perplexica had corpora (ADR-037); the model is not offered one."""

    assert set(WebSearchTool.parameters["properties"]) == {"query", "max_results"}


def test_search_error_is_failure_observation():
    class _Broken:
        name = "broken"

        async def search(self, query: str, *, max_results: int = 5):
            raise RuntimeError("boom")

    ctx = ToolContext(search_provider=_Broken(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "q"}, ctx))
    assert not result.ok
    assert "search failed" in result.error


def test_an_empty_answer_says_so():
    class _Empty:
        name = "empty"

        async def search(self, query: str, *, max_results: int = 5):
            return []

    ctx = ToolContext(search_provider=_Empty(), notes=NotesStore())
    result = asyncio.run(WebSearchTool().execute({"query": "nothing"}, ctx))
    assert result.ok
    assert result.output == "No results for “nothing”."


def test_a_repeated_search_points_to_its_results_instead_of_asking_again():
    """Live, a 2B worker ran one search five times and read none of it."""

    calls: list[str] = []

    class _Counting(_PlainProvider):
        async def search(self, query: str, *, max_results: int = 5):
            calls.append(query)
            return await super().search(query, max_results=max_results)

    tool = WebSearchTool()
    ctx = ToolContext(search_provider=_Counting(), notes=NotesStore())
    asyncio.run(tool.execute({"query": "Rust 1.0 release"}, ctx))

    again = asyncio.run(tool.execute({"query": "  rust 1.0   RELEASE "}, ctx))

    assert calls == ["Rust 1.0 release"]
    assert again.ok
    assert "fetch_page" in again.output
    assert asyncio.run(tool.execute({"query": "Rust 2.0"}, ctx)).ok
    assert calls == ["Rust 1.0 release", "Rust 2.0"]


def test_a_failed_search_can_be_asked_again():
    class _Flaky(_PlainProvider):
        def __init__(self) -> None:
            self.calls = 0

        async def search(self, query: str, *, max_results: int = 5):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("rate-limited")
            return await super().search(query, max_results=max_results)

    provider = _Flaky()
    tool = WebSearchTool()
    ctx = ToolContext(search_provider=provider, notes=NotesStore())

    assert not asyncio.run(tool.execute({"query": "q"}, ctx)).ok
    retried = asyncio.run(tool.execute({"query": "q"}, ctx))

    assert retried.ok and retried.output.startswith("1. Alpha")
    assert provider.calls == 2
