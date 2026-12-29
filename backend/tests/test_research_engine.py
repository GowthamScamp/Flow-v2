"""The staged research engine (ADR-040, ADR-058): each stage within its ceiling.

A scripted model answers by role (router, planner, evidence, writer...), a
fake search engine returns pages with passages, and a scaled-down preset runs
the same stage timeline in well under a second, so a stalled model shows the
deadlines at work without a slow test.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from app.agent.cancel import CancelToken
from app.agent.content import content_text
from app.agent.events import ChatMessage
from app.agent.loop import AgentLoop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.research import scholarly
from app.research.clock import RunClock, RunStopped, run_stage
from app.research.engine import Engine
from app.research.evidence import (
    Evidence,
    floor_evidence,
    parse_evidence,
    split_sentences,
)
from app.research.gate import Candidate, gate, tier_of
from app.research.pipeline import PipelineConfig, ResearchPipeline, output_format
from app.research.presets import DEEP_ENDS, PRESETS, STANDARD_ENDS, Preset, resolve
from app.research.router import SubPlan, heuristic_route, parse_plan, parse_route
from app.research.scholarly import Paper
from app.research.writer import CitationStream, check, cite, source_numbers
from app.search.base import ExtractedPage, SearchFilters, SearchResult
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry
from app.tools.research.all import worker_registry
from app.tools.research.notes import NotesStore
from app.usage import CallModel

QUESTION = "When was the Kerr metric discovered and what does it describe?"

PAGES = {
    "https://en.wikipedia.org/wiki/Kerr_metric": (
        "Kerr metric - Wikipedia",
        "The Kerr metric describes the geometry of spacetime around a rotating "
        "black hole. It was discovered by Roy Kerr in 1963. The metric is an "
        "exact solution of the Einstein field equations.",
    ),
    "https://arxiv.org/abs/0706.0622": (
        "The Kerr spacetime: a brief introduction",
        "Roy Kerr published the rotating solution in 1963 in Physical Review "
        "Letters. The spacetime has two horizons when the spin is below the "
        "mass. Astrophysical black holes are expected to be described by it.",
    ),
    "https://www.youtube.com/watch?v=1": ("A video", "Watch this video about it now"),
    "https://example.com/blog": (
        "A blog post",
        "Some people think the Kerr metric was found in 1965, which is wrong "
        "according to most textbooks on general relativity.",
    ),
}


@pytest.fixture(autouse=True)
def _no_paper_network(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Key-free paper search, answered here instead of by OpenAlex or arXiv."""

    asked: list[str] = []

    async def papers(query: str, limit: int, since: object) -> list[Paper]:
        asked.append(query)
        return [
            Paper(
                title="The Kerr spacetime",
                url="https://arxiv.org/abs/0706.0622",
                abstract="Roy Kerr published the rotating solution in 1963.",
                published="2007-06-05",
                source="arxiv",
            )
        ]

    monkeypatch.setitem(scholarly.PAPER_SOURCES, "openalex", papers)
    monkeypatch.setitem(scholarly.PAPER_SOURCES, "arxiv", papers)
    return asked


def _scaled(preset: Preset, factor: float) -> Preset:
    """The same timeline, ``factor`` times faster."""

    return replace(
        preset,
        budget_s=preset.budget_s * factor,
        hard_stop_s=preset.hard_stop_s * factor,
        ends={key: value * factor for key, value in preset.ends.items()},
    )


class FakeSearch:
    name = "fake"

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.queries: list[tuple[str, SearchFilters | None]] = []
        self.extracted: list[list[str]] = []

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        self.queries.append((query, filters))
        await asyncio.sleep(self.delay)
        return [
            SearchResult(title=title, url=url, snippet=text, published="2024-01-02")
            for url, (title, text) in list(PAGES.items())[:max_results]
        ]

    async def extract(
        self,
        urls: list[str],
        *,
        query: str | None = None,
        chunks_per_source: int = 3,
        timeout_seconds: float = 10.0,
    ) -> list[ExtractedPage]:
        self.extracted.append(list(urls))
        return [
            ExtractedPage(url, PAGES[url][1] + " " + PAGES[url][1])
            for url in urls
            if url in PAGES
        ]


class RoleModel:
    """Answers each engine role from its system prompt."""

    def __init__(
        self,
        *,
        stall_writer: bool = False,
        route: str = "research",
        intent: str = "factual",
    ) -> None:
        self.stall_writer = stall_writer
        self.route = route
        self.intent = intent
        self.systems: list[str] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        prompt = content_text(request.messages[-1].content)
        self.systems.append(system)
        if "route a research question" in system:
            text = json.dumps(
                {
                    "mode": self.route,
                    "intent": self.intent,
                    "fresh": "any",
                    "topic": "general",
                    "queries": [
                        "kerr metric discovery",
                        "kerr metric 1963",
                        "rotating black hole",
                    ],
                }
            )
        elif "plan deep research" in system:
            text = json.dumps(
                {
                    "subs": [
                        {
                            "q": "When was the Kerr metric found?",
                            "queries": ["kerr 1963"],
                            "hard": True,
                        },
                        {
                            "q": "What does the Kerr metric describe?",
                            "queries": ["kerr metric rotating"],
                        },
                        {
                            "q": "Is it accepted for real black holes?",
                            "queries": ["kerr astrophysical"],
                        },
                    ]
                }
            )
        elif "extract evidence" in system:
            picks = []
            for line in prompt.splitlines():
                if line.startswith("Source ") and ":" in line:
                    number = int(line.split()[1].rstrip(":"))
                    picks.append(
                        {
                            "source": number,
                            "sentences": [1, 2],
                            "claim": "Kerr found it.",
                        }
                    )
            text = json.dumps({"evidence": picks})
        elif "needs its full text" in system:
            text = json.dumps({"read": [1, 2]})
        elif "review research coverage" in system:
            text = json.dumps({"gaps": []})
        elif "outline a research report" in system:
            text = json.dumps(
                {
                    "sections": [
                        {"heading": "Discovery", "evidence": ["E1"]},
                        {"heading": "Meaning", "evidence": ["E2"]},
                    ]
                }
            )
        elif "chat summary" in system:
            text = (
                "Roy Kerr found the metric in 1963 [E1]. "
                "It describes rotating black holes [E2]."
            )
        elif "write a research answer" in system or "Write only the section" in prompt:
            if self.stall_writer:
                yield StreamTextDelta(delta="The Kerr metric was found in 1963 [E1]. ")
                await asyncio.sleep(30)
            text = (
                "The Kerr metric was discovered by Roy Kerr in 1963 [E1]. It "
                "describes spacetime around a rotating black hole [E2][E3]."
            )
        elif "check whether quoted evidence supports" in system:
            text = json.dumps({"verdicts": []})
        else:
            text = "A plain answer."
        yield StreamTextDelta(delta=text)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content=text),
                stop_reason="end_turn",
            )
        )


def _model() -> CallModel:
    return CallModel(provider_id="fake", model="role", token_kind="ollama")


def _pipeline(
    model: RoleModel,
    search: FakeSearch | None,
    preset: Preset,
    *,
    style: str = "chat",
    slots: int = 4,
) -> tuple[ResearchPipeline, AgentLoop, NotesStore]:
    notes = NotesStore()
    ctx = ToolContext(notes=notes, search_provider=search)
    loop = AgentLoop(model, ToolRegistry(ctx), "You research.")
    pipeline = ResearchPipeline(
        orchestrator=model,
        worker=model,
        orchestrator_model=_model(),
        worker_model=_model(),
        record_call=None,
        conversation=loop,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=preset,
            limited_sources=search is None,
            web_search_available=search is not None,
            style=style,
            worker_concurrency=slots,
        ),
    )
    return pipeline, loop, notes


async def _run(
    pipeline: ResearchPipeline, cancel: CancelToken | None = None
) -> list[Any]:
    return [event async for event in pipeline.run_turn(QUESTION, cancel=cancel)]


def _text(events: list[Any]) -> str:
    return "".join(event.delta for event in events if event.type == "text_delta")


def _updates(events: list[Any], kind: str) -> list[dict[str, Any]]:
    return [
        event.data
        for event in events
        if event.type == "research" and event.kind == kind
    ]


# -- Standard, end to end ----------------------------------------------------------


async def test_standard_answers_with_numbered_citations_and_sources():
    search = FakeSearch()
    pipeline, loop, notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )

    events = await _run(pipeline)
    text = _text(events)

    assert "[E" not in text  # tags become citation numbers as they stream
    assert "Roy Kerr in 1963 [1]" in text
    assert (
        "## Sources" in text and "<https://en.wikipedia.org/wiki/Kerr_metric>" in text
    )
    assert "Checked automatically" in text and "**Confidence:**" in text
    # Three fast searches with passages, in parallel; plus papers (scholarly).
    assert [filters.depth for _, filters in search.queries if filters] == ["fast"] * 3
    assert all(
        filters.chunks_per_source == 3 for _, filters in search.queries if filters
    )
    # What the answer rests on is kept as evidence for follow-ups and reports.
    assert notes.run_notes() and pipeline.last_report is not None
    assert pipeline.last_report.sources[0].number == 1
    assert pipeline.last_report.grounded
    stages = [item["stage"] for item in _updates(events, "stage")]
    assert stages[:3] == ["route", "search", "gate"] and "deliver" in stages
    finished = _updates(events, "finished")[0]
    assert finished["credits"] <= 4
    assert loop.history[-1].content == text
    assert events[-1].type == "turn_end" and not events[-1].stopped


async def test_the_question_is_searched_while_the_router_decides():
    # Time to first token: the first results are in when the route is, and the
    # run still makes three searches in all (within Standard's four credits).
    search = FakeSearch()
    pipeline, _, _ = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )

    events = await _run(pipeline)

    asked = [query for query, _ in search.queries]
    assert asked[0] == QUESTION and len(asked) == 3
    assert "kerr metric discovery" in asked
    assert _updates(events, "finished")[0]["credits"] <= 4


async def test_a_greeting_spends_no_search_on_the_early_look():
    search = FakeSearch()
    pipeline, _, _ = _pipeline(
        RoleModel(route="chat"), search, _scaled(PRESETS["standard"], 0.0125)
    )

    events = [event async for event in pipeline.run_turn("thanks!")]

    assert _text(events) == "A plain answer."
    assert search.queries == []


async def test_standard_keeps_its_deadlines_when_the_writer_stalls():
    preset = _scaled(PRESETS["standard"], 0.005)  # the whole run in about 1.2 s
    pipeline, _, _ = _pipeline(RoleModel(stall_writer=True), FakeSearch(), preset)

    started = time.monotonic()
    events = await _run(pipeline)
    elapsed = time.monotonic() - started

    assert elapsed < preset.budget_s + 1.0
    text = _text(events)
    # What was written before the deadline is the answer, marked as cut short.
    assert "found in 1963 [1]" in text
    assert "This answer was cut short" in text
    assert "minute" not in text
    assert pipeline.last_report is not None
    assert pipeline.last_report.stopped_by_budget == "cut short"


class SilentWriter(RoleModel):
    """A model that routes and picks evidence, then writes nothing: what a
    rate-limited free model did on the live run (2026-10-31)."""

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        if "write a research answer" in system or "chat summary" in system:
            yield StreamDone(
                CompletionResult(
                    message=ChatMessage(role="assistant", content=""),
                    stop_reason="end_turn",
                )
            )
            return
        async for event in super().stream(request):
            yield event


async def test_evidence_with_no_written_answer_is_given_in_the_sources_words():
    pipeline, _, _ = _pipeline(
        SilentWriter(), FakeSearch(), _scaled(PRESETS["standard"], 0.0125)
    )

    text = _text(await _run(pipeline))

    assert "here is what the sources say" in text
    assert "No source could be read" not in text
    assert "“The Kerr metric describes" in text and "[1]" in text
    assert "[E" not in text and "## Sources" in text
    assert pipeline.last_report is not None and pipeline.last_report.grounded


async def test_a_deep_report_with_no_written_summary_has_one_summary_heading():
    pipeline, _, _ = _pipeline(
        SilentWriter(), FakeSearch(), _scaled(PRESETS["deep"], 0.015), style="detailed"
    )

    chat = _text(await _run(pipeline))

    assert chat.count("## Summary") == 1
    assert "here is what the sources say" in chat and "[1]" in chat
    report = pipeline.last_report
    assert report is not None and "## Methodology" in report.markdown


def test_quotes_carry_no_markdown_from_the_page():
    split = split_sentences(
        "# LiFePO4 vs NMC Home Solar Batteries compared in full\n"
        "- **LFP** cells last 6000 cycles in [lab tests](https://x.org/a).\n"
        "| Chemistry | lasts much longer than NMC in home use |"
    )

    assert split.items == [
        "LiFePO4 vs NMC Home Solar Batteries compared in full",
        "LFP cells last 6000 cycles in lab tests.",
        "Chemistry lasts much longer than NMC in home use",
    ]


def test_a_quote_is_a_sentence_not_the_pages_title_or_menu():
    # Live (2026-10-31): a page's breadcrumb, title and first heading came on
    # one line, and the floor quoted them as its best "sentence".
    source = Candidate(
        "https://a.org",
        "A",
        "Home News LFP vs NMC Batteries: A Deep Dive for Home Storage "
        "# LFP vs NMC batteries for home storage\n"
        "LFP batteries last about 6000 cycles, while NMC lasts about 2000.",
    )
    split = {1: split_sentences(source.text)}

    assert "LFP vs NMC batteries for home storage" in split[1].items
    floor = floor_evidence(
        "How do LFP and NMC batteries compare for home storage?",
        [source],
        split,
        per_source=1,
    )
    assert [item.quote for item in floor] == [
        "LFP batteries last about 6000 cycles, while NMC lasts about 2000."
    ]


async def test_slow_searches_are_cut_off_and_the_run_still_answers():
    preset = _scaled(PRESETS["standard"], 0.005)
    pipeline, _, _ = _pipeline(RoleModel(), FakeSearch(delay=5), preset)

    started = time.monotonic()
    events = await _run(pipeline)

    assert time.monotonic() - started < preset.budget_s + 1.0
    assert "Model knowledge — not verified" in _text(events)
    assert pipeline.last_report is not None and not pipeline.last_report.grounded


async def test_without_web_search_the_answer_is_labelled_model_knowledge():
    pipeline, _, _ = _pipeline(RoleModel(), None, _scaled(PRESETS["standard"], 0.0125))

    text = _text(await _run(pipeline))

    assert "No web search is set up" in text
    assert "[1]" not in text


async def test_a_greeting_is_answered_without_research():
    search = FakeSearch()
    pipeline, _, _ = _pipeline(
        RoleModel(route="chat"), search, _scaled(PRESETS["standard"], 0.0125)
    )

    text = _text(await _run(pipeline))

    assert text == "A plain answer."
    # The question looked like research, so its own search had started while
    # the router decided; nothing more is searched once it says "chat".
    assert [query for query, _ in search.queries] == [QUESTION]


async def test_stop_ends_a_run_at_once():
    cancel = CancelToken()
    pipeline, _, _ = _pipeline(
        RoleModel(stall_writer=True), FakeSearch(), PRESETS["standard"]
    )

    async def stop_soon() -> None:
        await asyncio.sleep(0.3)
        cancel.cancel()

    started = time.monotonic()
    stopper = asyncio.create_task(stop_soon())
    events = await _run(pipeline, cancel)
    await stopper

    assert time.monotonic() - started < 3.0
    assert events[-1].type == "turn_end" and events[-1].stopped


# -- Deep, end to end -----------------------------------------------------------------


async def test_deep_writes_a_report_with_a_summary_and_methodology():
    search = FakeSearch()
    pipeline, _, _ = _pipeline(
        RoleModel(), search, _scaled(PRESETS["deep"], 0.015), style="detailed"
    )

    events = await _run(pipeline)
    chat = _text(events)
    report = pipeline.last_report

    assert report is not None
    assert "## Methodology" in report.markdown and "## Sources" in report.markdown
    assert "## Discovery" in report.markdown and "[E" not in report.markdown
    # The report card under the answer links the report (ADR-058).
    assert "## Summary" in chat and "Report panel" not in chat
    assert _updates(events, "plan")[0]["sub_questions"]
    assert _updates(events, "brief")[0]["markdown"].startswith("## Interim brief")
    # Advanced depth for the hard sub-question only.
    depths = [filters.depth for _, filters in search.queries if filters]
    assert depths.count("advanced") == 1
    assert search.extracted  # D4 read the chosen pages in full
    assert _updates(events, "finished")[0]["credits"] <= 25


async def test_deep_on_a_local_model_writes_in_one_pass():
    model = RoleModel()
    pipeline, _, _ = _pipeline(
        model,
        FakeSearch(),
        _scaled(PRESETS["deep"], 0.015),
        style="detailed",
        slots=1,
    )

    events = await _run(pipeline)

    report = pipeline.last_report
    assert report is not None and "Roy Kerr in 1963 [1]" in report.markdown
    assert events[-1].type == "turn_end"
    # One call writes the report: no outline, and no call per section.
    assert sum("write a research answer" in system for system in model.systems) == 1
    assert not [s for s in model.systems if "outline a research report" in s]


# -- the parts -------------------------------------------------------------------------


def test_citations_are_renumbered_by_source_even_across_chunks():
    ledger = [
        Evidence(1, 1, "https://a.org/x", "A", "c", "quote one here"),
        Evidence(2, 2, "https://b.org/y", "B", "c", "quote two here"),
        Evidence(3, 1, "https://a.org/x", "A", "c", "quote three here"),
    ]
    numbers, order = source_numbers(ledger)

    assert order == ["https://a.org/x", "https://b.org/y"]
    assert cite("Fact [E1][E3]. Other [E2, E9].", numbers) == "Fact [1]. Other [2]."
    stream = CitationStream(numbers)
    shown = stream.feed("It was 1963 [E") + stream.feed("2] and more") + stream.flush()
    assert shown == "It was 1963 [2] and more"
    # A tag that is not in the ledger goes with the space before it, even when
    # the space and the tag arrive in different chunks.
    dropped = cite("A rotating hole [E9]. Next [E1].", numbers)
    assert dropped == "A rotating hole. Next [1]."
    stream = CitationStream(numbers)
    shown = stream.feed("A rotating hole ") + stream.feed("[E9].") + stream.flush()
    assert shown == "A rotating hole."
    # Two tags of one source, streamed apart, are one citation (live: "[4][4]").
    stream = CitationStream(numbers)
    shown = stream.feed("Fact [E1]") + stream.feed("[E3]. Other [E2]") + stream.flush()
    assert shown == "Fact [1]. Other [2]"


def test_the_check_flags_a_number_the_evidence_does_not_contain():
    ledger = [
        Evidence(
            1, 1, "https://a.org", "A", "c", "Kerr found it in 1963.", numbers=["1963"]
        )
    ]

    found = check(
        "Kerr found it in 1963 [E1]. Kerr found it in 1965 [E1]. "
        "This sentence cites a tag that is not there [E7].",
        ledger,
    )

    assert found.cited == 3
    assert len(found.unmatched_numbers) == 1 and "1965" in found.unmatched_numbers[0]
    assert found.invalid_tags == ["E7"]


def test_evidence_quotes_are_the_sources_own_sentences():
    source = Candidate(
        "https://a.org", "A", PAGES["https://en.wikipedia.org/wiki/Kerr_metric"][1]
    )
    split = {1: split_sentences(source.text)}

    picked = parse_evidence(
        json.dumps(
            {"evidence": [{"source": 1, "sentences": [2, 99], "claim": "Kerr, 1963."}]}
        ),
        {1: source},
        split,
        [],
    )
    floor = floor_evidence("When did Kerr discover it?", [source], split)

    assert picked[0].quote == "It was discovered by Roy Kerr in 1963."
    assert picked[0].numbers == ["1963"] and picked[0].date == "1963"
    assert floor and all(item.quote in source.text for item in floor)


async def test_the_gate_dedupes_tiers_and_keeps_two_per_domain():
    results = [
        Candidate("https://www.example.org/a?utm_source=x", "A", "alpha beta text one"),
        Candidate("https://example.org/a", "A again", "alpha beta text two"),
        Candidate("https://example.org/b", "B", "alpha text three"),
        Candidate("https://example.org/c", "C", "alpha text four"),
        Candidate("https://nasa.gov/k", "NASA", "alpha beta gamma"),
        Candidate(
            "https://old.example.net/x", "Old", "alpha beta", published="2001-01-01"
        ),
    ]

    result = await gate(
        "alpha beta", results, keep=8, freshness_days=365, reranker=None
    )

    urls = [item.url for item in result.kept]
    assert (
        # Told apart by its plain form, but listed at the address it was found at:
        # a site may exist only at www.
        "https://www.example.org/a" in urls
        and len([u for u in urls if "example.org" in u]) == 2
    )
    assert (
        tier_of("https://nasa.gov/k") == "T1"
        and tier_of("https://github.com/x/y") == "T1"
    )
    reasons = " ".join(item.reason for item in result.rejected)
    assert (
        "older than the question allows" in reasons and "more than 2 results" in reasons
    )


async def test_a_freshness_window_never_leaves_no_sources():
    # The live run (2026-10-31): "the latest stable version of Python" read as
    # "this week", every result was older, and the answer had no source.
    results = [
        Candidate(f"https://site{n}.org/p", f"P{n}", "python release text", published=d)
        for n, d in enumerate(["2025-10-07", "2024-10-01", "2025-04-08", "2023-06-06"])
    ]

    result = await gate(
        "latest stable python", results, keep=8, freshness_days=7, reranker=None
    )

    kept = {item.published for item in result.kept}
    assert kept == {"2025-10-07", "2025-04-08", "2024-10-01"}
    assert [item.url for item in result.rejected] == ["https://site3.org/p"]


async def test_the_gate_keeps_everything_the_user_gave():
    # A cover page scored below ten results and a linked page was "too old": the
    # user's own sources left the run without a word (B-316, ADR-034).
    class Reranker:
        ready = True

        async def scores(self, query: str, documents: list[str]) -> list[float]:
            return [0.0 if "Contents" in text else 0.9 for text in documents]

    mine = [
        Candidate("attachment:f1", "report.pdf", "Contents 1 2 3", origin="user"),
        Candidate(
            "https://example.org/mine",
            "Mine",
            "Contents of an old page",
            published="2019-03-01",
            origin="user",
        ),
    ]
    found = [
        Candidate(f"https://site{n}.org/p", f"P{n}", f"text number {n}")
        for n in range(30)
    ]

    for reranker in (Reranker(), None):
        result = await gate(
            "the latest numbers",
            [*mine, *found],
            keep=10,
            freshness_days=30,
            reranker=reranker,
        )
        assert [item.url for item in result.kept[:2]] == [item.url for item in mine]
        assert len(result.kept) == 10

    # More files than places: the user's all stay, and the web gets none.
    files = [
        Candidate(f"attachment:f{n}", f"{n}.pdf", f"file {n}", origin="user")
        for n in range(12)
    ]
    result = await gate(
        "q", [*files, *found], keep=10, freshness_days=None, reranker=None
    )
    assert len(result.kept) == 12


async def test_deep_reads_everything_the_user_gave():
    # Of 25 sources it read the 16 that ranked best, and only those with a passage
    # among the best: the user's own could be neither (B-335, ADR-034).
    pipeline, _, _ = _pipeline(RoleModel(), None, PRESETS["deep"])
    engine = Engine(
        hooks=pipeline,
        preset=PRESETS["deep"],
        output="detailed",
        question="How did revenue change this year?",
        notes=NotesStore(),
        search=None,
        reranker=None,
        slots=1,
        local_model=True,
        cancel=CancelToken(),
    )
    plan = [SubPlan(question=f"topic{n} revenue") for n in range(6)]
    pages = [
        Candidate(
            f"https://site{n}.org/p",
            f"P{n}",
            f"The topic{n % 6} revenue of company number {n} grew by {n} percent.",
            score=0.9,
        )
        for n in range(24)
    ]
    mine = [
        Candidate(
            "attachment:f1",
            "report.pdf",
            "Our own revenue fell by a third over the year, against the plan. "
            + "Nothing else in this long file has to do with it at all. " * 40,
            origin="user",
            score=0.1,
        )
    ]

    ledger = await engine._read(plan, [*mine, *pages])

    assert "attachment:f1" in {item.url for item in ledger}
    assert len({item.url for item in ledger}) == 16


def test_the_router_reads_the_model_or_falls_back_to_heuristics():
    route = parse_route(
        '```json\n{"mode":"research","intent":"news","fresh":"week",'
        '"queries":["kerr metric","rotating hole"]}\n```',
        "q",
    )
    assert (
        route is not None
        and route.freshness == "week"
        and route.queries == ["kerr metric", "rotating hole"]
    )
    assert parse_route("I cannot do that", "q") is None

    fallback = heuristic_route("What is the latest news about the Kerr metric study?")
    assert fallback.intent == "scholarly" and fallback.freshness == "month"
    # "Latest" alone is recent, not this week's: a release can be months old.
    assert heuristic_route("What is the latest stable Python?").freshness == "year"
    assert heuristic_route("What happened in the markets today?").freshness == "week"
    assert len(fallback.queries) == 3 and not fallback.from_model
    assert heuristic_route("thanks!").mode == "chat"
    plan = parse_plan(
        json.dumps({"subs": [{"q": f"Q number {i}", "hard": True} for i in range(6)]}),
        "q",
    )
    assert len(plan) == 5 and sum(sub.hard for sub in plan) == 3


async def test_a_stage_past_its_deadline_uses_its_fallback_and_stop_stops():
    clock = RunClock(1.0, 0.9)

    async def slow() -> str:
        await asyncio.sleep(5)
        return "late"

    assert (
        await run_stage(clock, "x", 0.1, slow, lambda: "fallback", CancelToken())
        == "fallback"
    )
    assert clock.stages[-1].outcome == "deadline"

    async def broken() -> str:
        raise ValueError("boom")

    assert (
        await run_stage(clock, "y", 0.8, broken, lambda: "kept", CancelToken())
        == "kept"
    )
    cancel = CancelToken()
    cancel.cancel()
    with pytest.raises(RunStopped):
        await run_stage(clock, "z", 0.8, slow, lambda: "x", cancel)


def test_modes_and_formats():
    assert set(PRESETS) == {"standard", "deep"}
    assert resolve("quick").name == "standard"
    assert resolve("deep", max_cost_usd=0.1).max_cost_usd == 0.1
    # Ceilings, not a schedule (ADR-058): about 4 and 10 minutes at most.
    assert PRESETS["standard"].hard_stop_s == 228 and STANDARD_ENDS["write"] == 195
    assert PRESETS["deep"].hard_stop_s == 588 and DEEP_ENDS["wave2"] == 390
    assert output_format("brief") == "chat" and output_format("bogus") == "chat"


async def test_a_scholarly_question_also_searches_papers_without_any_key(
    _no_paper_network: list[str],
):
    pipeline, _, _ = _pipeline(
        RoleModel(intent="scholarly"),
        FakeSearch(),
        _scaled(PRESETS["standard"], 0.0125),
    )

    text = _text(await _run(pipeline))

    assert _no_paper_network == [QUESTION]
    assert "arxiv.org/abs/0706.0622" in text
