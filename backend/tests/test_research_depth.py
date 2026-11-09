"""Research depth set by the work, within the owner's ceilings (ADR-058).

The owner's review (2026-11-08): Standard does moderate research and takes at
most about four minutes, Deep does real deep research in about ten, and no
time is shown in the chat. Two formats -- an answer or a report -- with the
report's shape taken from the question.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from types import SimpleNamespace
from typing import cast

import pytest

from app.agent.cancel import CancelToken
from app.agent.content import content_text
from app.agent.events import ChatMessage
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.research.clock import RunClock, run_stage
from app.research.engine import Engine
from app.research.evidence import Evidence
from app.research.presets import PRESETS
from app.research.writer import report_shape
from app.settings.models import ResearchSettings
from tests.test_research_engine import (
    FakeSearch,
    RoleModel,
    _no_paper_network,  # noqa: F401 - fixture, used by name
    _pipeline,
    _run,
    _scaled,
    _text,
)

pytestmark = pytest.mark.usefixtures("_no_paper_network")

_TIME = re.compile(r"\b(minute|minutes|seconds|in time|time limit)\b", re.IGNORECASE)


def test_the_ceilings_are_the_owners_and_each_stage_fits_inside_them():
    standard, deep = PRESETS["standard"], PRESETS["deep"]
    assert 180 <= standard.budget_s <= 240
    assert 540 <= deep.budget_s <= 600
    for preset in (standard, deep):
        ends = list(preset.ends.values())
        assert ends == sorted(ends), f"{preset.name}: stages out of order"
        assert ends[-1] < preset.hard_stop_s < preset.budget_s


def test_deep_does_more_work_than_standard():
    standard, deep = PRESETS["standard"], PRESETS["deep"]
    assert (standard.read_full, standard.gap_rounds) == (4, 0)
    assert (deep.read_full, deep.gap_rounds) == (12, 3)
    assert deep.keep > standard.keep
    assert deep.tavily_credits > standard.tavily_credits


@pytest.mark.parametrize(
    ("question", "intent", "expected"),
    [
        ("Rust vs Go for a web server?", "comparison", "comparison"),
        ("Is it true that we only use 10% of our brain?", "factual", "fact_check"),
        ("What does the research on sleep and memory say?", "scholarly", "literature"),
        ("How did the Kerr metric come about?", "factual", "detailed"),
    ],
)
def test_a_report_takes_the_shape_its_question_asks_for(question, intent, expected):
    assert report_shape("detailed", question, intent) == expected
    # An answer in the chat stays one, whatever the question.
    assert report_shape("chat", question, intent) == "chat"


@pytest.mark.parametrize(
    ("stored", "loaded"),
    [
        ("comparison", "detailed"),
        ("literature", "detailed"),
        ("fact_check", "detailed"),
        ("brief", "chat"),
        ("chat", "chat"),
        ("detailed", "detailed"),
    ],
)
def test_saved_settings_with_a_retired_format_still_load(stored, loaded):
    assert ResearchSettings(default_format=stored).default_format == loaded


def test_b184_a_sentence_given_twice_is_quoted_once():
    same = "Roy Kerr found the metric that describes rotating black holes in 1963."
    ledger = [
        Evidence(1, 1, "https://a.org/x", "A", "c", same),
        Evidence(2, 2, "https://b.org/y", "B", "c", same.upper()),
        Evidence(3, 1, "https://a.org/x", "A", "c", f"  {same}  "),
        Evidence(4, 3, "https://c.org/z", "C", "c", "It was published in 1963."),
    ]
    engine = cast(Engine, SimpleNamespace(_question="kerr metric 1963"))
    quoted = Engine._quotes(engine, ledger)
    assert quoted.count("Roy Kerr found") + quoted.count("ROY KERR FOUND") == 1
    assert "published in 1963" in quoted


async def test_standard_reads_its_best_pages_in_full():
    search = FakeSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.0125)
    )
    events = await _run(pipeline)
    assert search.extracted, "Standard reads pages in full, not only snippets"
    assert 1 <= len(search.extracted[0]) <= PRESETS["standard"].read_full
    text = _text(events)
    assert "[1]" in text
    assert not _TIME.search(text)


async def test_deep_plans_with_the_model_on_a_local_model_too():
    model = RoleModel()
    pipeline, _loop, _notes = _pipeline(
        model, FakeSearch(), _scaled(PRESETS["deep"], 0.015), style="detailed"
    )
    pipeline.configure(replace(pipeline.config, local_model=True))
    await _run(pipeline)
    assert any("plan deep research" in system for system in model.systems)


class GapsTwice(RoleModel):
    """Finds gaps in the first two reviews of coverage, none in the third."""

    def __init__(self) -> None:
        super().__init__()
        self.reviews = 0

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        if "review research coverage" not in system:
            async for event in super().stream(request):
                yield event
            return
        self.systems.append(system)
        self.reviews += 1
        gaps = (
            [{"q": f"gap {self.reviews}", "query": f"kerr gap query {self.reviews}"}]
            if self.reviews <= 2
            else []
        )
        text = json.dumps({"gaps": gaps})
        yield StreamTextDelta(delta=text)
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content=text),
                stop_reason="end_turn",
            )
        )


class FreshPages(FakeSearch):
    """Each gap search finds a page not seen before."""

    async def search(self, query, *, max_results=5, filters=None):
        results = await super().search(query, max_results=max_results, filters=filters)
        if query.startswith("kerr gap query"):
            for result in results:
                result.url = f"{result.url}?{query.replace(' ', '-')}"
        return results


async def test_deep_searches_again_for_gaps_until_none_are_left():
    model, search = GapsTwice(), FreshPages()
    pipeline, _loop, _notes = _pipeline(
        model, search, _scaled(PRESETS["deep"], 0.015), style="detailed"
    )
    events = await _run(pipeline)
    asked = [query for query, _ in search.queries]
    assert "kerr gap query 1" in asked and "kerr gap query 2" in asked
    assert model.reviews == 3, "a third review found nothing and ended the rounds"
    text = _text(events)
    assert "## Summary" in text
    # The report card under the answer replaces the old pointer sentence.
    assert "Report panel" not in text
    assert not _TIME.search(text)


# -- Write now -------------------------------------------------------------------------


async def test_write_now_ends_a_waiting_stage_at_once_and_spares_later_ones():
    clock = RunClock(100, 95)
    cancel = CancelToken()

    async def slow() -> str:
        await asyncio.sleep(30)
        return "late"

    async def quick() -> str:
        await asyncio.sleep(0.2)
        return "done"

    waiting = asyncio.ensure_future(
        run_stage(clock, "search", 50, slow, lambda: "fallback", cancel)
    )
    await asyncio.sleep(0.05)
    assert clock.hurry(60)
    assert await asyncio.wait_for(waiting, 2) == "fallback"
    assert clock.elapsed() >= 60
    # The writing stage, after the jump, keeps its whole window.
    assert await run_stage(clock, "write", 90, quick, lambda: "cut", cancel) == "done"
    # Once past, a second Write now changes nothing.
    assert not clock.hurry(10)


class _SlowSearch(FakeSearch):
    """A search that takes 30 s, and says when it has started."""

    def __init__(self) -> None:
        super().__init__(delay=30)
        self.searching = asyncio.Event()

    async def search(self, query, *, max_results=5, filters=None):
        self.searching.set()
        return await super().search(query, max_results=max_results, filters=filters)


async def test_write_now_delivers_an_answer_without_waiting_for_the_search():
    search = _SlowSearch()
    pipeline, _loop, _notes = _pipeline(
        RoleModel(), search, _scaled(PRESETS["standard"], 0.25)
    )
    started = time.monotonic()
    run = asyncio.ensure_future(_run(pipeline))
    await asyncio.wait_for(search.searching.wait(), 5)
    assert pipeline.write_now()
    events = await asyncio.wait_for(run, 10)
    assert time.monotonic() - started < 8, "the search window was 10 s"
    assert _text(events).strip(), "an answer is still written"
    assert any(getattr(event, "kind", None) == "write_now" for event in events), (
        "the activity is told"
    )
    assert not pipeline.write_now(), "nothing is running any more"
