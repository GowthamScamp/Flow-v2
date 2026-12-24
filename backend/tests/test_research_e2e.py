"""
Phase 6 exit criterion: research mode end-to-end, offline.

Drives the *real* research loop (real tools, registry, notes store, synthesize)
with a scripted mock model and an offline two-source corpus that serves both the
search hits and the page bodies. Proves the whole workflow — decompose → search
→ read full pages → note with sources → synthesize → write a cited report — and
that the report's inline [n] citations map to a source list built from the notes'
real sources.

No API key, no network: exactly the "runs on a bare machine" guarantee.
"""

from __future__ import annotations

import pytest

from app.agent.factory import build_research_loop
from app.llm.mock_client import MockLLMClient
from app.llm.scenarios import research_mona_lisa_scenario
from app.search.corpus import CorpusSearchProvider, ResearchCorpus, mona_lisa_corpus
from app.tools.research.notes import NotesStore


async def _run(loop, prompt):
    """Collect every event the loop emits over the whole (multi-round) turn."""
    events = []
    async for ev in loop.run_turn(prompt):
        events.append(ev)
    return events


def _final_text(events) -> str:
    return "".join(e.delta for e in events if e.type == "text_delta")


def _tool_calls(events):
    return [(e.name, e.args) for e in events if e.type == "tool_call"]


@pytest.mark.asyncio
async def test_research_mode_end_to_end_produces_cited_report():
    notes = NotesStore()
    corpus = mona_lisa_corpus()
    loop = build_research_loop(
        llm=MockLLMClient(research_mona_lisa_scenario()),
        search_provider=CorpusSearchProvider(corpus),
        page_fetcher=corpus.fetch,
        notes=notes,
    )

    events = await _run(loop, "Who painted the Mona Lisa, and where is it displayed?")

    calls = _tool_calls(events)
    names = [name for name, _ in calls]

    # The full workflow actually ran, in order: search -> read -> note, twice,
    # then synthesize.
    assert names.count("web_search") == 2
    assert names.count("fetch_page") == 2
    assert names.count("save_note") == 4
    assert names.count("synthesize") == 1
    assert (
        names.index("web_search") < names.index("fetch_page") < names.index("save_note")
    )
    assert names[-1] == "synthesize"  # synthesize is the last tool before the report

    # Notes were actually saved with their real sources (two distinct sources).
    assert len(notes) == 4
    assert len(notes.unique_sources()) == 2

    # The final report is cited: inline [1]/[2] markers AND a source list mapping
    # them to the URLs the notes came from.
    report = _final_text(events)
    assert "[1]" in report and "[2]" in report
    for src in notes.unique_sources():
        assert src in report, f"source {src} missing from the report's source list"
    assert "Leonardo da Vinci" in report
    assert "Louvre" in report


@pytest.mark.asyncio
async def test_fetch_page_reads_from_corpus_offline():
    """fetch_page must go through the injected corpus fetcher (no network) and
    still clean the HTML to readable prose."""
    from app.tools.base import ToolContext
    from app.tools.research.fetch_page import FetchPageTool

    corpus = mona_lisa_corpus()
    ctx = ToolContext(page_fetcher=corpus.fetch)
    r = await FetchPageTool().execute(
        {"url": "https://corpus.example/mona-lisa/painter"}, ctx
    )
    assert r.ok
    assert "Leonardo da Vinci" in r.output
    assert "site menu" not in r.output  # <nav> stripped
    assert "copyright" not in r.output  # <footer> stripped
    assert "# Mona Lisa: the painter" in r.output  # title captured


@pytest.mark.asyncio
async def test_corpus_search_returns_no_hits_for_unknown_query():
    assert await CorpusSearchProvider(ResearchCorpus()).search("Mona Lisa") == []
    # Nor from a corpus that has pages, just none for this question.
    provider = CorpusSearchProvider(mona_lisa_corpus())
    assert await provider.search("Who painted the Mona Lisa?")
    assert await provider.search("something entirely unrelated") == []


@pytest.mark.asyncio
async def test_corpus_fetch_unknown_url_is_a_notfound_page():
    corpus = mona_lisa_corpus()
    body, content_type = await corpus.fetch("https://corpus.example/does-not-exist")
    assert "Not found" in body
    assert content_type == "text/html"
