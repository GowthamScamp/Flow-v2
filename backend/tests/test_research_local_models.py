"""Research with a small local model and the built-in search (ADR-038).

Found by running research live on qwen3.5:2b with DuckDuckGo (2026-10-20):
workers read the right pages and never quoted them, one page a site keeps
from robots announced that web verification was gone, DuckDuckGo blocked the
burst of queries three parallel workers sent, and the workers that should take
turns on a local model did not.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx
import pytest

from app.agent.events import ToolResultEvent
from app.realtime.schemas import ResearchOptions
from app.research.pipeline import PipelineConfig
from app.research.presets import resolve
from app.search import duckduckgo
from app.search.base import SearchError
from app.tools.research.read_source import best_quotes
from app.ws import _Connection, _search_unavailable
from tests.test_research_pipeline import (
    EXCERPT,
    PAGE_URL,
    RoleModel,
    _collect,
    _pipeline,
)

# -- B-097: workers on a local model take turns --------------------------------


class _OverlapModel(RoleModel):
    """Counts how many worker calls are in flight at once."""

    def __init__(self) -> None:
        super().__init__(
            sub_questions=["When was Rust 1.0 released?", "Who made Rust?"]
        )
        self.active = 0
        self.most = 0

    async def stream(self, request):
        system = str(request.messages[0].content)
        worker = "You are a research worker" in system
        if worker:
            self.active += 1
            self.most = max(self.most, self.active)
            await asyncio.sleep(0.01)
        try:
            async for event in super().stream(request):
                yield event
        finally:
            if worker:
                self.active -= 1


class _Socket:
    async def send_json(self, value: dict[str, Any]) -> None:
        del value


def test_a_runs_own_options_keep_the_workers_taking_turns():
    model = _OverlapModel()
    pipeline, conversation, _notes = _pipeline(model)
    # As chat_socket builds it for an Ollama session.
    pipeline.configure(
        PipelineConfig(
            preset=resolve("quick"),
            limited_sources=True,
            web_search_available=False,
            worker_concurrency=1,
        )
    )
    connection = _Connection(_Socket(), conversation, mode="research")
    connection.set_research_pipeline(pipeline, limited=True)

    # Each prompt applies that run's preset and rules; that used to put the
    # concurrency back to three, so local workers evicted each other's cache.
    connection.configure_research_run(ResearchOptions(preset="quick"))
    asyncio.run(_collect(pipeline, "When was Rust 1.0 released, and who made it?"))

    assert pipeline.worker_concurrency == 1
    assert model.most == 1


# -- B-098: what a worker read is evidence, even unquoted ----------------------


def test_pages_read_but_not_quoted_still_become_evidence():
    pipeline, _conversation, notes = _pipeline(RoleModel(save_notes=False))

    asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    report = pipeline.last_report
    assert report is not None and report.grounded
    kept = notes.run_notes()
    assert kept, "the page the worker read was not kept as evidence"
    source = notes.source_for(PAGE_URL)
    assert source is not None
    page_text = " ".join(source.content.split())
    for note in kept:
        assert note.source == PAGE_URL
        # Verbatim from the fetched page, as save_note requires.
        assert note.excerpt and " ".join(note.excerpt.split()) in page_text
    assert any(EXCERPT in (note.excerpt or "") for note in kept)


def test_a_worker_that_read_nothing_still_has_no_evidence():
    """B-031 stands: nothing read means no sourced report."""

    pipeline, _conversation, _notes = _pipeline(
        RoleModel(save_notes=False, read_pages=False)
    )
    asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    report = pipeline.last_report
    assert report is not None
    assert not report.grounded and report.basis == "model_knowledge"


def test_a_worker_keeps_at_most_four_quotes(monkeypatch):
    """ADR-038: two per page and four per worker. The cap was checked only
    between pages, so three one-quote pages and a two-quote page kept five
    (B-108)."""

    import json

    from app.agent.events import ToolCall
    from tests import test_research_pipeline

    names = ("second", "third", "fourth")
    extra = [f"https://example.org/page-{name}" for name in names]
    pages = {
        url: (
            "<html><head><title>Rust</title></head><body><article><p>"
            f"Rust 1.0 was released on May 15, 2015, the {name} page says, "
            "after years of development at Mozilla Research.</p>"
            "</article></body></html>"
        )
        for url, name in zip(extra, names, strict=True)
    }

    original = test_research_pipeline.corpus

    async def corpus(url: str) -> tuple[str, str]:
        if url in pages:
            return pages[url], "text/html"
        return await original(url)

    def quotes(text: str, query: str, *, count: int = 2, limit: int = 400) -> list[str]:
        del query, limit
        wanted = 2 if "fourth" in text else 1
        return [text[:30], text[30:60]][:wanted][:count]

    monkeypatch.setattr(test_research_pipeline, "corpus", corpus)
    monkeypatch.setattr("app.research.pipeline.best_quotes", quotes)
    model = RoleModel(
        save_notes=False,
        worker_extra=[
            ToolCall(f"w-extra-{index}", "fetch_page", json.dumps({"url": url}))
            for index, url in enumerate(extra)
        ],
    )
    pipeline, _conversation, notes = _pipeline(model)

    asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    kept = notes.run_notes()
    assert len({note.source for note in kept}) == 4
    assert len(kept) == 4


def test_kept_quotes_are_whole_sentences_that_answer():
    text = (
        "Rust is a systems language. Its compiler is written in Rust. "
        "Rust 1.0 was released on May 15, 2015, after years of development. "
        "The community grew quickly afterwards. " * 3
    )

    quotes = best_quotes(text, "When was Rust 1.0 released?", count=2, limit=200)

    assert quotes
    assert all(len(quote) <= 200 for quote in quotes)
    assert any("Rust 1.0 was released on May 15, 2015" in quote for quote in quotes)
    assert all(quote in text for quote in quotes)


# -- B-099: a page that cannot be read is not search going down ---------------


def _result(name: str, ok: bool, summary: str) -> ToolResultEvent:
    return ToolResultEvent(
        tool_call_id="c1", name=name, ok=ok, summary=summary, duration_ms=1
    )


def test_a_page_that_cannot_be_read_is_not_search_going_down():
    robots = _result(
        "fetch_page",
        False,
        "could not fetch page: this site's robots.txt asks automated readers "
        "not to fetch this page; use another source.",
    )
    failed_search = _result(
        "web_search", False, "search failed: all search providers failed"
    )

    assert _search_unavailable(robots) is False
    assert _search_unavailable(_result("web_search", True, "1. A result")) is False
    assert _search_unavailable(failed_search) is True


# -- B-100: DuckDuckGo is paced, and waits out a rate limit ----------------------

RESULTS_HTML = (
    '<div class="result"><a class="result__a" href="https://example.com/a">'
    'A result</a><a class="result__snippet">The snippet.</a></div>'
)


class _NoPacer:
    async def wait(self, url: str) -> None:
        del url


class _Recorder:
    def __init__(self, responses: list[int]) -> None:
        self.responses = list(responses)
        self.calls = 0

    async def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
        self.calls += 1
        status = self.responses.pop(0) if self.responses else 200
        body = RESULTS_HTML if status == 200 else "<html>anomaly-modal</html>"
        return httpx.Response(status, text=body)


@pytest.mark.asyncio
async def test_duckduckgo_waits_out_a_rate_limit_and_retries(monkeypatch):
    recorder = _Recorder([202, 200])
    waits: list[float] = []

    async def no_sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(duckduckgo, "request_bounded", recorder.request)
    monkeypatch.setattr(duckduckgo, "_sleep", no_sleep)
    monkeypatch.setattr(duckduckgo, "_pacer", lambda: _NoPacer())

    results = await duckduckgo.DuckDuckGoSearchProvider().search("rust 1.0 release")

    assert [result.url for result in results] == ["https://example.com/a"]
    assert recorder.calls == 2
    assert waits and waits[0] >= duckduckgo.RATE_LIMIT_BACKOFF_S[0]


@pytest.mark.asyncio
async def test_duckduckgo_gives_up_after_its_backoff(monkeypatch):
    recorder = _Recorder([202] * 10)

    async def no_sleep(seconds: float) -> None:
        return None

    monkeypatch.setattr(duckduckgo, "request_bounded", recorder.request)
    monkeypatch.setattr(duckduckgo, "_sleep", no_sleep)
    monkeypatch.setattr(duckduckgo, "_pacer", lambda: _NoPacer())

    with pytest.raises(SearchError, match="rate-limiting"):
        await duckduckgo.DuckDuckGoSearchProvider().search("rust")
    assert recorder.calls == 1 + len(duckduckgo.RATE_LIMIT_BACKOFF_S)


@pytest.mark.asyncio
async def test_a_blocked_duckduckgo_is_left_alone_for_a_while(monkeypatch):
    """Live, a blocked DuckDuckGo cost every later query its full backoff."""

    recorder = _Recorder([202] * 10)
    monkeypatch.setattr(duckduckgo, "request_bounded", recorder.request)
    provider = duckduckgo.DuckDuckGoSearchProvider()
    with pytest.raises(SearchError):
        await provider.search("first")
    asked = recorder.calls

    with pytest.raises(SearchError) as paused:
        await provider.search("second")

    # No request, no waiting: the model is told what to use instead.
    assert recorder.calls == asked
    assert "search_wikipedia" in str(paused.value)


@pytest.mark.asyncio
async def test_duckduckgo_queries_are_spaced(monkeypatch):
    recorder = _Recorder([])
    spaced: list[str] = []

    class Pacer:
        async def wait(self, url: str) -> None:
            spaced.append(url)

    monkeypatch.setattr(duckduckgo, "request_bounded", recorder.request)
    monkeypatch.setattr(duckduckgo, "_pacer", lambda: Pacer())

    provider = duckduckgo.DuckDuckGoSearchProvider()
    await provider.search("one")
    await provider.search("two")

    assert spaced == [duckduckgo._ENDPOINT, duckduckgo._ENDPOINT]


def test_duckduckgo_has_its_own_pace():
    from app.research.web import HOST_INTERVALS_S

    assert HOST_INTERVALS_S["html.duckduckgo.com"] >= 2.0
