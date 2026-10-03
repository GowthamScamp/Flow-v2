from __future__ import annotations

import pytest

from app.tools.base import ToolContext
from app.tools.research.fetch_page import FetchPageTool
from app.tools.research.notes import NotesStore
from app.tools.research.save_note import SaveNoteTool
from app.tools.research.synthesize import SynthesizeTool


@pytest.mark.asyncio
async def test_fetch_page_counts_only_current_run_sources_and_enforces_limit_before_io():
    notes = NotesStore()
    notes.register_source("https://example.com/prior", "prior evidence")
    notes.begin_run()
    calls: list[str] = []

    async def fetch(url: str):
        calls.append(url)
        return f"evidence for {url}", "text/plain"

    context = ToolContext(notes=notes, page_fetcher=fetch, max_sources=1)
    first = await FetchPageTool().execute(
        {"url": "https://example.com/current"}, context
    )
    second = await FetchPageTool().execute(
        {"url": "https://example.com/blocked"}, context
    )
    repeat = await FetchPageTool().execute(
        {"url": "https://example.com/current"}, context
    )

    assert first.ok and repeat.ok
    assert not second.ok and "source limit reached (1)" in (second.error or "")
    assert calls == ["https://example.com/current", "https://example.com/current"]
    assert len(notes.sources()) == 2
    assert len(notes.run_sources()) == 1


@pytest.mark.asyncio
async def test_new_run_resets_source_budget_but_preserves_library():
    notes = NotesStore()

    async def fetch(url: str):
        return url, "text/plain"

    context = ToolContext(notes=notes, page_fetcher=fetch, max_sources=1)
    notes.begin_run()
    assert (await FetchPageTool().execute({"url": "https://example.com/a"}, context)).ok
    notes.begin_run()
    assert len(notes.sources()) == 1 and notes.run_sources() == []
    assert (await FetchPageTool().execute({"url": "https://example.com/b"}, context)).ok


@pytest.mark.asyncio
async def test_save_note_and_synthesis_ignore_prior_run_evidence():
    notes = NotesStore()
    prior = notes.register_source("https://example.com/prior", "prior excerpt")
    notes.add("prior fact", prior.url, excerpt="prior excerpt")
    notes.begin_run()
    context = ToolContext(notes=notes)

    rejected = await SaveNoteTool().execute(
        {"text": "reuse prior", "source": prior.url, "excerpt": "prior excerpt"},
        context,
    )
    empty = await SynthesizeTool().execute({}, context)
    assert not rejected.ok and "not fetched in this research run" in (
        rejected.error or ""
    )
    assert not empty.ok and "no notes" in (empty.error or "")

    notes.register_source(prior.url, "prior excerpt")
    accepted = await SaveNoteTool().execute(
        {"text": "current fact", "source": prior.url, "excerpt": "prior excerpt"},
        context,
    )
    synthesis = await SynthesizeTool().execute({}, context)
    assert accepted.ok and synthesis.ok
    assert "current fact" in (synthesis.output or "")
    assert "prior fact" not in (synthesis.output or "")
