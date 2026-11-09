"""Research with a small local model and the built-in search (ADR-038).

Found by running research live on qwen3.5:2b with DuckDuckGo (2026-10-20):
workers read the right pages and never quoted them, one page a site keeps
from robots announced that web verification was gone, DuckDuckGo blocked the
burst of queries three parallel workers sent, and the workers that should take
turns on a local model did not. The staged engine (ADR-040) keeps the last
rule: on a local model its calls take turns.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolResultEvent
from app.agent.loop import AgentLoop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.realtime.schemas import ResearchOptions
from app.research.pipeline import PipelineConfig, ResearchPipeline
from app.research.presets import PRESETS
from app.research.writer import SUMMARY_SYSTEM, TAG_REMINDER, WRITE_SYSTEM
from app.search import duckduckgo
from app.search.base import SearchError
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry
from app.tools.research.all import worker_registry
from app.tools.research.notes import NotesStore
from app.tools.research.read_source import best_quotes
from app.ws import _Connection, _search_unavailable
from tests.test_research_engine import (
    QUESTION,
    FakeSearch,
    RoleModel,
    _model,
    _scaled,
)

# -- B-097: calls on a local model take turns ----------------------------------


class _OverlapModel(RoleModel):
    """Counts how many model calls are in flight at once, and which roles."""

    def __init__(self) -> None:
        super().__init__()
        self.active = 0
        self.most = 0
        self.prefilled: list[str] = []
        self.prompts: list[str] = []

    async def prefill(self, request: CompletionRequest) -> int | None:
        self.prefilled.append(content_text(request.messages[0].content))
        return 1

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.prompts.append(content_text(request.messages[-1].content))
        self.active += 1
        self.most = max(self.most, self.active)
        await asyncio.sleep(0.01)
        try:
            async for event in super().stream(request):
                yield event
        finally:
            self.active -= 1


class _Socket:
    async def send_json(self, value: dict[str, Any]) -> None:
        del value


def test_a_runs_own_options_keep_a_local_models_calls_taking_turns(
    monkeypatch: pytest.MonkeyPatch,
):
    # The scripted model stands in for Ollama, whose prompt cache it warms.
    monkeypatch.setattr("app.research.pipeline.OllamaClient", _OverlapModel)
    model = _OverlapModel()
    notes = NotesStore()
    conversation = AgentLoop(
        model,
        ToolRegistry(ToolContext(notes=notes, search_provider=FakeSearch())),
        "research",
    )
    # As chat_socket builds it for an Ollama session.
    pipeline = ResearchPipeline(
        orchestrator=model,
        worker=model,
        orchestrator_model=_model(),
        worker_model=_model(),
        record_call=None,
        conversation=conversation,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=PRESETS["standard"],
            limited_sources=False,
            web_search_available=True,
            worker_concurrency=1,
            local_model=True,
        ),
    )
    connection = _Connection(_Socket(), conversation, mode="research")
    connection.set_research_pipeline(pipeline, limited=False)

    # Each prompt applies that run's mode and format; that used to put the
    # concurrency back to three, so local calls evicted each other's cache.
    connection.configure_research_run(ResearchOptions(preset="standard"))

    async def run() -> None:
        async for _event in pipeline.run_turn(QUESTION):
            pass

    asyncio.run(run())

    assert pipeline.worker_concurrency == 1
    assert pipeline.config.local_model
    assert model.most == 1
    # For the first token's sake a local Standard run asks the model only to
    # write: the route is the heuristic one and the evidence is the floor.
    assert not [s for s in model.systems if "route a research question" in s]
    assert not [s for s in model.systems if "extract evidence" in s]
    assert [s for s in model.systems if "write a research answer" in s]
    # ...and the writer's instructions were read into its cache during search.
    assert model.prefilled == [WRITE_SYSTEM]


def _local_deep(model: _OverlapModel) -> tuple[ResearchPipeline, str]:
    """A Deep run in a report format on a local model; the chat it wrote."""

    notes = NotesStore()
    conversation = AgentLoop(
        model,
        ToolRegistry(ToolContext(notes=notes, search_provider=FakeSearch())),
        "research",
    )
    pipeline = ResearchPipeline(
        orchestrator=model,
        worker=model,
        orchestrator_model=_model(),
        worker_model=_model(),
        record_call=None,
        conversation=conversation,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=_scaled(PRESETS["deep"], 0.015),
            limited_sources=False,
            web_search_available=True,
            style="detailed",
            worker_concurrency=1,
            local_model=True,
        ),
    )

    async def run() -> str:
        text: list[str] = []
        async for event in pipeline.run_turn(QUESTION):
            if event.type == "text_delta":
                text.append(event.delta)
        return "".join(text)

    return pipeline, asyncio.run(run())


def test_deep_on_a_local_model_streams_its_summary_before_the_report(
    monkeypatch: pytest.MonkeyPatch,
):
    # Live on qwen3.5:2b (2026-10-31): the triage and evidence calls each ran
    # to their deadlines, so they come from code and the summary is written
    # first. The plan is the model's again (ADR-058): it is what makes Deep
    # deep, and the ten-minute ceiling leaves it room.
    monkeypatch.setattr("app.research.pipeline.OllamaClient", _OverlapModel)
    model = _OverlapModel()

    pipeline, chat = _local_deep(model)

    assert model.most == 1
    for role in ("needs its full text", "extract evidence"):
        assert not [s for s in model.systems if role in s]
    assert [s for s in model.systems if "plan deep research" in s]
    summary = next(i for i, s in enumerate(model.systems) if "chat summary" in s)
    report = next(i for i, s in enumerate(model.systems) if "research answer" in s)
    assert summary < report
    assert model.prefilled == [SUMMARY_SYSTEM]
    assert chat.count("## Summary") == 1
    # The summary comes before the check note and the sources; the report
    # card under the answer links the report (ADR-058).
    assert chat.index("Roy Kerr found the metric in 1963 [1]") < chat.index(
        "## Sources"
    )
    assert "Report panel" not in chat
    assert pipeline.last_report is not None
    assert "Roy Kerr in 1963 [1]" in pipeline.last_report.markdown
    # The report's prompt ends with the tagging rule, for a small model.
    assert model.prompts[report].endswith(TAG_REMINDER)


class _UntaggedReport(_OverlapModel):
    """Writes its report without a single evidence tag, as qwen3.5:2b did."""

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        if "write a research answer" not in content_text(request.messages[0].content):
            async for event in super().stream(request):
                yield event
            return
        self.systems.append(content_text(request.messages[0].content))
        self.prompts.append(content_text(request.messages[-1].content))
        text = "The Kerr metric is old. It describes rotating black holes."
        yield StreamTextDelta(delta=text)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content=text),
                stop_reason="end_turn",
            )
        )


def test_a_report_without_tags_keeps_the_sources_words_and_says_so(
    monkeypatch: pytest.MonkeyPatch,
):
    # Live: the report tagged nothing, so the run counted as model knowledge
    # though its summary was cited from the web.
    monkeypatch.setattr("app.research.pipeline.OllamaClient", _UntaggedReport)

    pipeline, _ = _local_deep(_UntaggedReport())

    report = pipeline.last_report
    assert report is not None
    assert "The Kerr metric is old." in report.markdown
    assert "## What the sources say" in report.markdown
    assert "2 sentences of the report name no source" in report.markdown
    assert report.grounded and report.basis == "mixed"
    assert report.verification["unsupported"] >= 2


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
