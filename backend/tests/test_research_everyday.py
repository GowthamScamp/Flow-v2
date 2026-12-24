"""Research as people use it: in their language, with their files, on a slow
afternoon, with a model or a search engine that misbehaves.

Reuses the role-answering model and fake search of ``test_research_engine``.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from types import SimpleNamespace
from typing import Any, cast

import pytest

from app.agent.cancel import CancelToken
from app.agent.content import ImagePart, TextPart, content_text
from app.agent.events import ChatMessage
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.research.clock import RunClock
from app.research.engine import Engine
from app.research.evidence import floor_evidence, split_sentences
from app.research.gate import Candidate, gate
from app.research.pipeline import ResearchPipeline, UserFile
from app.research.presets import PRESETS
from app.research.quality import normalize_url, plain_url, relevance_score
from app.research.router import heuristic_route, keywords
from app.research.text import words
from app.research.verify import citation_pairs, lexical_support
from app.research.writer import check, mark
from app.search.base import SearchError, SearchFilters, SearchResult
from app.tools.base import ApprovalDecision, ApprovalRequest
from app.tools.research.notes import NotesStore
from tests.test_research_engine import (
    PAGES,
    QUESTION,
    FakeSearch,
    RoleModel,
    _no_paper_network,  # noqa: F401 - fixture, used by name
    _pipeline,
    _run,
    _scaled,
    _text,
    _updates,
)

pytestmark = pytest.mark.usefixtures("_no_paper_network")

ASKED = {
    "Russian": (
        "Какая высота горы Эверест?",
        "Высота горы Эверест составляет 8848,86 метра. Она была измерена заново.",
        "8848,86",
    ),
    "Hindi": (
        "ताजमहल का निर्माण कब हुआ?",
        "ताजमहल का निर्माण 1632 में शुरू हुआ था। यह आगरा शहर में स्थित है।",
        "1632",
    ),
    "Tamil": (
        "செயற்கை நுண்ணறிவு எப்போது தொடங்கியது?",
        "செயற்கை நுண்ணறிவு ஆய்வு 1956 ஆம் ஆண்டில் தொடங்கியது. பின்னர் அது வளர்ந்தது.",
        "1956",
    ),
    "Arabic": (
        "متى بدأ بناء تاج محل؟",
        "بدأ بناء تاج محل في عام 1632 في مدينة أغرا. وقد بناه شاه جهان.",
        "1632",
    ),
    "Chinese": (
        "珠穆朗玛峰有多高?",
        "珠穆朗玛峰高8848.86米。它位于中国和尼泊尔的边界。",
        "8848.86",
    ),
}


class OnePage(FakeSearch):
    """Every search finds one page."""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.text = text

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        self.queries.append((query, filters))
        return [SearchResult("A page", "https://www.example.org/page/", self.text)]


def _local(pipeline: ResearchPipeline) -> ResearchPipeline:
    """On a local model the evidence is chosen by code alone."""

    pipeline.configure(replace(pipeline.config, local_model=True, worker_concurrency=1))
    return pipeline


async def _ask(pipeline: ResearchPipeline, message: Any, **kwargs: Any) -> list[Any]:
    return [event async for event in pipeline.run_turn(message, **kwargs)]


def _standard() -> Any:
    return _scaled(PRESETS["standard"], 0.0125)


# -- any language ----------------------------------------------------------------


@pytest.mark.parametrize("language", sorted(ASKED))
@pytest.mark.parametrize("mode", ["standard", "deep"])
async def test_a_question_in_any_language_finds_its_evidence(mode: str, language: str):
    # Words were a-z only, so a question in another script fitted no sentence:
    # "No source could be read", with the answer on the page.
    question, page, figure = ASKED[language]
    pipeline, _, notes = _pipeline(
        RoleModel(), OnePage(page), _scaled(PRESETS[mode], 0.0125)
    )

    events = await _ask(_local(pipeline), question)

    assert "Model knowledge" not in _text(events)
    assert any(figure in (note.excerpt or "") for note in notes.all())
    # Listed at the address it was found at, which may be the only one there is.
    assert "<https://www.example.org/page/>" in _text(events)


def test_a_page_in_another_script_counts_on_the_search_engines_word():
    question, _, _ = ASKED["Tamil"]
    page = Candidate(
        url="https://a.org/x",
        title="AI",
        text="The field was named at Dartmouth in 1956. Menus and links and more here",
    )
    [first, *_] = floor_evidence(question, [page], {1: split_sentences(page.text)})
    assert "1956" in first.quote
    # In the question's own script, a sentence that shares nothing is left out.
    assert floor_evidence("bees", [page], {1: split_sentences(page.text)}) == []


def test_english_words_are_what_they_were():
    text = "The Kerr metric\u2019s “spin” is 0.998; x_y at 12,000 km."
    assert words(text) == ["the", "kerr", "metric", "spin", "998", "000"]
    assert relevance_score("naïve café", "a naive cafe") == 1.0
    assert keywords("செயற்கை நுண்ணறிவு என்றால் என்ன") == [
        "செயற்கை",
        "நுண்ணறிவு",
        "என்றால்",
        "என்ன",
    ]
    queries = heuristic_route(ASKED["Tamil"][0]).queries
    assert all("செயற்கை நுண்ணறிவு" in query for query in queries)


async def test_two_pages_that_share_only_a_year_are_two_pages():
    pages = [
        Candidate("https://a.cn/1", "北京2024年天气", "北京今年的天气比往年更热一些"),
        Candidate("https://b.cn/2", "上海2024年经济", "上海今年的经济增长比去年更快"),
    ]
    result = await gate("2024", pages, keep=8, freshness_days=None, reranker=None)
    assert len(result.kept) == 2


def test_support_and_sentences_are_read_in_other_scripts():
    claim = "Высота Эвереста 8848 метров"
    assert lexical_support(claim, ["Высота Эвереста — 8848 метров над морем"]) > 0.7
    assert lexical_support(claim, ["Высота Эвереста — 8611 метров"]) == 0.0
    assert (
        check("第一句话在这里说明情况[E1]。第二句话在这里也说明情况[E1]。", []).cited
        == 2
    )


# -- addresses and citations -----------------------------------------------------


def test_an_address_is_shown_as_found_and_compared_in_its_plain_form():
    found = "http://www.Example.com/docs/?utm_source=x&b=2&a=1#top"
    assert plain_url(found) == "http://www.Example.com/docs/?b=2&a=1"
    assert normalize_url(found) == normalize_url("https://example.com/docs?a=1&b=2")
    assert plain_url("https://a.org/x y>z#/guide") == "https://a.org/x%20y%3Ez#/guide"
    assert normalize_url("https://a.org:port/") == "https://a.org:port/"


def test_an_unconfirmed_sentence_is_marked_itself_not_its_paragraph():
    draft = (
        "It grew by 5 percent [E1]. It is more than before [E2]. It stayed [E3].\nEnd."
    )
    marked = mark(draft, ["It is more than before ."], " (?)")
    assert marked.startswith(
        "It grew by 5 percent [E1]. It is more than before [E2]. (?) It stayed"
    )
    assert mark(draft, [], " (?)") == draft


def test_the_source_list_is_not_a_claim_about_each_source():
    report = (
        "Found in 1963 [1].\n\n## Sources\n\n[1] Kerr — a.org. <https://a.org/>\n\n"
        "## Methodology\n\n- kerr [2]\n"
    )
    assert citation_pairs(report) == [(1, "Found in 1963 .")]


# -- the user's time, money and files --------------------------------------------


async def test_time_spent_on_an_approval_is_not_taken_from_the_search():
    # Web search asks by default. Allowed after a while, the search's share of
    # the clock was gone: nothing was searched.
    search = FakeSearch()
    pipeline, _, _ = _pipeline(RoleModel(), search, _standard())

    async def slow(request: ApprovalRequest) -> ApprovalDecision:
        await asyncio.sleep(0.9)  # past the scaled search stage (0.5 s)
        return ApprovalDecision(approved=True)

    pipeline.configure(replace(pipeline.config, web_search="ask"))
    pipeline._conversation.tool_context.approve = slow
    events = await _run(pipeline)

    assert search.queries and "[1]" in _text(events)
    assert pipeline.last_report is not None and pipeline.last_report.grounded


def test_write_now_during_an_approval_still_jumps_the_clock():
    now = [100.0]
    clock = RunClock(240, 228, clock=lambda: now[0])
    now[0] += 5
    with clock.paused():
        now[0] += 60
        assert clock.elapsed() == 5
        assert clock.hurry(110)
    assert clock.elapsed() == 110


@pytest.mark.parametrize(
    ("cap", "spent", "over"),
    [(0.0, 0.0, False), (0.0, 0.01, True), (0.5, 0.49, False), (0.5, 0.5, True)],
)
def test_a_cap_of_zero_means_spend_nothing_not_do_nothing(
    cap: float, spent: float, over: bool
):
    pipeline, _, notes = _pipeline(RoleModel(), None, PRESETS["deep"])
    pipeline._cost = spent
    engine = Engine(
        hooks=pipeline,
        preset=replace(PRESETS["deep"], max_cost_usd=cap),
        output="chat",
        question=QUESTION,
        notes=notes,
        search=None,
        reranker=None,
        slots=1,
        local_model=True,
        cancel=CancelToken(),
    )
    assert engine._over_spend() is over


async def test_a_free_run_with_a_zero_cap_still_looks_for_gaps():
    model = GapModel()
    preset = replace(_scaled(PRESETS["deep"], 0.0125), max_cost_usd=0.0)
    pipeline, _, _ = _pipeline(model, FakeSearch(), preset)
    await _run(pipeline)
    assert any("review research coverage" in system for system in model.systems)


class GapModel(RoleModel):
    """Answers the coverage review with ``gaps``."""

    def __init__(self, gaps: object = (), **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.gaps = gaps

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        if "review research coverage" not in system:
            async for event in super().stream(request):
                yield event
            return
        self.systems.append(system)
        text = json.dumps(
            {"gaps": list(self.gaps) if isinstance(self.gaps, tuple) else self.gaps}
        )
        yield StreamTextDelta(delta=text)
        yield StreamDone(
            CompletionResult(ChatMessage(role="assistant", content=text), "end_turn")
        )


@pytest.mark.parametrize("gaps", [None, 3, "none"])
async def test_a_coverage_review_of_the_wrong_shape_does_not_end_the_run(gaps: object):
    pipeline, _, _ = _pipeline(
        GapModel(gaps), FakeSearch(), _scaled(PRESETS["deep"], 0.0125)
    )
    events = await _run(pipeline)
    assert _updates(events, "reflection")[0]["gaps"] == []
    assert pipeline.last_report is not None and pipeline.last_report.grounded


async def test_an_answer_deep_in_a_long_file_is_found():
    # Only a file's first 20,000 characters were read.
    filler = "Quarterly totals for the region were filed on time as usual. " * 900
    text = (
        filler
        + "The Kerr metric was discovered in 1963 by Roy Kerr in Texas. "
        + filler
    )

    async def load(ids: list[str]) -> list[UserFile]:
        return [UserFile(id="f1", name="book.txt", text=text, kind="text")]

    for mode in ("standard", "deep"):
        pipeline, _, notes = _pipeline(
            RoleModel(), None, _scaled(PRESETS[mode], 0.0125)
        )
        pipeline._load_files = load
        await _ask(
            _local(pipeline),
            [TextPart(text=QUESTION), TextPart(text="attachment:f1\nbook.txt")],
        )
        assert any("Roy Kerr in Texas" in (n.excerpt or "") for n in notes.all()), mode
        # Kept whole, once: the run used to put its shortened copy in its place.
        [source] = notes.sources()
        assert source.content == text


async def test_named_links_are_read_together(monkeypatch: pytest.MonkeyPatch):
    pipeline, _, _ = _pipeline(RoleModel(), FakeSearch(), _standard())
    running, most = 0, 0

    async def read_page(url: str, timeout_s: float) -> str | None:
        nonlocal running, most
        running += 1
        most = max(most, running)
        await asyncio.sleep(0.02)
        running -= 1
        return None

    monkeypatch.setattr(pipeline, "read_page", read_page)
    links = " ".join(f"https://a.org/{n}" for n in range(5))
    events = await _ask(pipeline, f"What do {links} say about the Kerr metric?")

    assert most == 5
    assert len(_updates(events, "user_sources")[-1]["sources"]) == 5


# -- things that go wrong --------------------------------------------------------


async def test_stop_keeps_the_part_of_the_answer_already_written():
    cancel = CancelToken()
    pipeline, loop, _ = _pipeline(
        RoleModel(stall_writer=True), FakeSearch(), PRESETS["standard"]
    )
    events: list[Any] = []
    async for event in pipeline.run_turn(QUESTION, cancel=cancel):
        events.append(event)
        if event.type == "text_delta" and "1963" in event.delta:
            cancel.cancel()

    assert events[-1].stopped
    kept = loop.history[-1]
    assert kept.incomplete and kept.error_code == "run_cancelled"
    text = content_text(kept.content)
    assert text.startswith("The Kerr metric was found in 1963 [1].")
    assert "## Sources" in text and "[1] " in text
    assert text.endswith("*Research stopped here, before the answer was finished.*")


class OneSectionFails(RoleModel):
    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        prompt = content_text(request.messages[-1].content)
        if "Write only the section '## Discovery'" in prompt:
            raise RuntimeError("rate limited")
        if "Write only the section" in prompt:
            await asyncio.sleep(0.05)
        async for event in super().stream(request):
            yield event


async def test_one_failed_section_does_not_take_the_others_with_it():
    pipeline, _, _ = _pipeline(
        OneSectionFails(),
        FakeSearch(),
        _scaled(PRESETS["deep"], 0.0125),
        style="detailed",
    )
    await _run(pipeline)
    report = pipeline.last_report
    assert report is not None and "## Meaning" in report.markdown
    assert "Some sections were cut short." in report.markdown


class Silent(RoleModel):
    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        raise RuntimeError("connection refused")
        yield  # pragma: no cover - makes this a generator


async def test_a_model_that_never_answers_is_said_so():
    pipeline, _, _ = _pipeline(Silent(), None, _standard())
    text = _text(await _run(pipeline))
    assert "Model knowledge" in text
    assert "The model did not answer either." in text and "Settings" in text


class NoCredits(FakeSearch):
    async def extract(self, urls: list[str], **kwargs: Any) -> Any:
        raise SearchError("Tavily credits are used up for this key.")


async def test_pages_are_read_here_when_the_service_refuses(
    monkeypatch: pytest.MonkeyPatch,
):
    pipeline, _, notes = _pipeline(RoleModel(), NoCredits(), _standard())
    read: list[str] = []

    async def read_page(url: str, timeout_s: float) -> str | None:
        read.append(url)
        return PAGES[url][1] + " Read in full here."

    monkeypatch.setattr(pipeline, "read_page", read_page)
    await _run(pipeline)
    assert read
    assert any("Read in full here" in source.content for source in notes.sources())


class Broken(FakeSearch):
    """Fails with something other than a SearchError."""

    async def search(self, query: str, **kwargs: Any) -> list[SearchResult]:
        self.queries.append((query, None))
        if query == QUESTION:
            raise ValueError("a bug in an adapter")
        return await super().search(query, **kwargs)


async def test_a_bug_in_one_search_or_the_page_library_does_not_end_a_deep_run():
    pipeline, _, _ = _pipeline(RoleModel(), Broken(), _scaled(PRESETS["deep"], 0.0125))

    async def library(words: list[str], since: float) -> Any:
        raise OSError("database is locked")

    pipeline._library = library
    await _run(pipeline)
    assert pipeline.last_report is not None and pipeline.last_report.grounded


async def test_a_search_that_times_out_is_reported():
    pipeline, _, _ = _pipeline(RoleModel(), FakeSearch(delay=30), _standard())
    started = time.monotonic()
    events = await _run(pipeline)
    assert time.monotonic() - started < 5
    # The question's own search has 5 s and is cut off with the stage; those
    # the stage bounds itself say that they ran out of time.
    errors = [item["error"] for item in _updates(events, "search_error")]
    assert "The search did not answer in time." in errors


async def test_a_chat_reply_names_earlier_files_rather_than_sending_them():
    seen: list[CompletionRequest] = []

    class Recording(RoleModel):
        async def stream(
            self, request: CompletionRequest
        ) -> AsyncIterator[StreamEvent]:
            seen.append(request)
            async for event in super().stream(request):
                yield event

    pipeline, loop, _ = _pipeline(Recording(route="chat"), FakeSearch(), _standard())
    loop.history.append(
        ChatMessage(
            role="user",
            content=[
                TextPart(text="Look at this"),
                ImagePart(path="attachment:abc", media_type="image/png"),
            ],
        )
    )
    loop.history.append(ChatMessage(role="assistant", content="A cat."))

    await _ask(pipeline, "thanks, that was useful to me")

    assert all(
        isinstance(message.content, str)
        for message in seen[-1].messages
        if message.role == "user"
    )
    assert NotesStore().all() == []


@pytest.mark.parametrize(
    "gap",
    [" " * 40_000, " \n" * 20_000, "\t \r\n" * 10_000, "[" * 40_000],
    ids=["spaces", "blank-lines", "tabs", "brackets"],
)
def test_a_page_of_nothing_much_does_not_hold_up_the_app(gap: str):
    text = (
        f"The first fact stands here in 1963. Contents{gap}page. "
        "The second fact follows in 1974."
    )

    started = time.perf_counter()
    found = split_sentences(text, "which fact")

    assert time.perf_counter() - started < 1.0
    assert found.items[0] == "The first fact stands here in 1963."
    assert found.items[-1] == "The second fact follows in 1974."


def test_an_apostrophe_does_not_change_how_a_claim_is_matched():
    excerpts = ["Researchers are improving the model by training it longer."]
    plain = lexical_support("The model's results improved with training", excerpts)

    assert plain > 0
    assert (
        lexical_support("The model\u2019s results improved with training", excerpts)
        >= plain
    )


async def test_a_long_source_is_split_without_holding_up_other_tasks(monkeypatch):
    threads: list[int] = []

    def split(text: str, question: str = "") -> object:
        threads.append(threading.get_ident())
        return split_sentences(text, question)

    monkeypatch.setattr("app.research.engine.split_sentences", split)
    pages: Any = [SimpleNamespace(best_text=f"Fact {n}. Another.") for n in range(2)]
    found = await Engine._split(cast(Any, None), "which fact", pages)

    assert list(found) == [1, 2]
    assert threads and threading.get_ident() not in threads
