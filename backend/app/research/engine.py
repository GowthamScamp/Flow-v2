"""The staged research engine: Standard does moderate research, Deep goes deep.

The owner's architecture (2026-10-30), stage for stage:

    Standard  S0 route+plan ∥ library · S1 search x3 (+papers) · S2 gate+rank
              · S3 evidence (∥ extract when thin) · S4 write, streamed
              · S5 verify · S6 deliver
    Deep      D0 route ∥ library · D1 plan · D2 search wave 1 (+papers)
              · D3 gate, rank, triage · D4 extract, primary-source chase,
              chunk+index · D5 read per sub-question (interim brief by code)
              · D6 reflect · D7 targeted wave 2 (D6-D7 up to three rounds)
              · D8 outline, sections, summary
              · D9 verify (+entailment on risky claims, one repair)
              · D10 deliver

Depth is set by the work (presets.py, ADR-058): a stage ends when its work is
done, and by its second on the clock at the latest -- Standard's ceiling is
about four minutes, Deep's about ten, and no time is shown to the user. A
stage cut off or gone wrong uses its fallback, so the run always delivers.
No model call has tools. Papers come from OpenAlex, which without a key allows
only a little use a day, and then from arXiv, which needs none.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal, Protocol

from ..agent.cancel import CancelToken
from ..search.base import (
    PageExtractor,
    SearchError,
    SearchFilters,
    SearchProvider,
    extractor_of,
    search_with,
)
from ..tools.research.notes import Note, NotesStore, Source, SourceMeta
from . import prompts, scholarly
from .clock import RunClock, RunStopped, bounded, run_stage
from .earlier import (
    LEANING_CHARS,
    Earlier,
    is_still_asked,
    points_back,
    with_subject,
)
from .evidence import (
    EVIDENCE_SYSTEM,
    Evidence,
    Sentences,
    evidence_prompt,
    floor_evidence,
    merge,
    parse_evidence,
    split_sentences,
    thin,
)
from .gate import TIER_LABEL, Candidate, GateResult, Rejected, Reranker, gate, tier_of
from .presets import Preset
from .quality import host_of, normalize_url, relevance_score
from .router import (
    FOLLOW_UP_RULE,
    FRESHNESS_DAYS,
    PLAN_SYSTEM,
    ROUTE_SYSTEM,
    STANDALONE_SYSTEM,
    Route,
    SubPlan,
    heuristic_plan,
    heuristic_route,
    keywords,
    one_question,
    parse_plan,
    parse_route,
)
from .text import words as words_of
from .writer import (
    OUTLINE_SYSTEM,
    REPORT_FORMATS,
    SUMMARY_SYSTEM,
    TAG_REMINDER,
    WRITE_SYSTEM,
    Check,
    CitationStream,
    check,
    check_note,
    cite,
    ledger_text,
    mark,
    report_shape,
    shape,
    source_numbers,
)

_log = logging.getLogger(__name__)

Role = Literal["worker", "reasoner"]
#: Credits per Tavily call: fast, ultra-fast and basic 1, advanced 2; an
#: extract 1 per five pages read (counted up front, as five-page batches).
_CREDITS = {"ultra-fast": 1, "fast": 1, "basic": 1, "advanced": 2}
#: Output tokens per second assumed before any call has been timed.
_DEFAULT_TPS = {"local": 20.0, "api": 50.0}
#: Passages of one page or file the reader chooses from: a found page's first
#: 36,000 characters or so, and all of a document the user supplied.
_PAGE_CHUNKS = 40
_USER_CHUNKS = 600
#: How much of one source's chosen passages is read for evidence: the user's
#: own document may be all there is to read, for every part of the question.
_PAGE_READ_CHARS = 6_000
_USER_READ_CHARS = 24_000


class Hooks(Protocol):
    """What the engine needs from the pipeline that runs it."""

    async def ask(
        self,
        system: str,
        prompt: str,
        *,
        role: Role,
        max_tokens: int,
        on_text: Callable[[str], None] | None = None,
    ) -> str: ...

    def update(self, kind: str, data: dict[str, Any]) -> None: ...

    def warm(self, system: str, role: Role) -> None: ...

    def write(self, text: str) -> None: ...

    def spent_usd(self) -> float: ...

    async def judge(
        self, batch: list[tuple[int, str, list[str]]]
    ) -> dict[int, str]: ...

    async def read_page(self, url: str, timeout_s: float) -> str | None: ...

    async def library(
        self, words: list[str], since: float
    ) -> list[tuple[str, str, str, str | None]]: ...

    async def persist(self, source: Source, note: Note | None) -> None: ...


@dataclass
class EngineResult:
    """What a run produced: the chat text, the report, and how it got there."""

    chat_markdown: str
    report_markdown: str
    sources: list[tuple[int, str, str | None, int]]
    verification: dict[str, Any]
    grounded: bool
    follow_ups: list[str] = field(default_factory=list)
    timings: list[dict[str, object]] = field(default_factory=list)
    credits: int = 0
    searches: int = 0
    extracts: int = 0
    stopped_at_limit: bool = False
    route: Route | None = None
    #: The user declined a round of searches (web search set to Ask, ADR-057).
    declined: bool = False


#: Ask mode (ADR-057): shown a round's label and queries, the user says yes or no.
ApproveRound = Callable[[str, list[str]], Awaitable[bool]]


@dataclass
class _Chunk:
    candidate: Candidate
    text: str


class Engine:
    """One research run. ``run`` returns the result; the text is streamed to
    the user through ``hooks.write`` as it is written."""

    def __init__(
        self,
        *,
        hooks: Hooks,
        preset: Preset,
        output: str,
        question: str,
        notes: NotesStore,
        search: SearchProvider | None,
        reranker: Reranker | None,
        slots: int,
        local_model: bool,
        cancel: CancelToken,
        guidance: Callable[[], str] | None = None,
        clock: RunClock | None = None,
        network: bool = True,
        web_off: bool = False,
        approve_round: ApproveRound | None = None,
        earlier: Earlier | None = None,
        chat_apart: bool = False,
    ) -> None:
        self._hooks = hooks
        self._preset = preset
        self._output = output
        self._question = question
        #: The chat above the question, which it may lean on.
        self._earlier = earlier
        #: The model for the small stages is another than the task's. It may be with
        #: another service, so it is given the question and never the chat.
        self._chat_apart = chat_apart
        self._notes = notes
        #: False when the user's permissions deny public network tools: no
        #: search, extract or paper call then, as for the tools themselves.
        self._network = network
        self._web_off = web_off
        self._search = search if network else None
        #: Ask mode: each round of searches waits for the user (ADR-057).
        self._approve_round = approve_round
        #: Pages may be read from the web; False after a declined round.
        self._read_web = network
        self._declined = False
        self._reranker = reranker
        self._slots = max(1, slots)
        self._local = local_model
        self._cancel = cancel
        self._guidance_of = guidance
        self._clock = clock or RunClock(preset.budget_s, preset.hard_stop_s)
        self._credits = 0
        #: Web searches and extract calls made, for the run's record.
        self._searches = 0
        self._extracts = 0
        self._queries: list[str] = []
        self._rejected: list[Rejected] = []
        self._tps: list[float] = []
        self._written: list[str] = []
        self._library_task: asyncio.Future[list[Candidate]] | None = None
        self._early_task: asyncio.Future[list[Candidate]] | None = None
        #: Its results are used once, by the first stage that searches.
        self._early_read = False
        #: The user's own files and named pages, read before the search.
        self._user: list[Candidate] = []
        #: The user's sources that could not be read, as "name (why)".
        self._unread: list[str] = []
        #: The sources the text on screen cites, listed if the run is stopped.
        self._citing: str = ""
        #: The answer is being written: what the user types now comes too late.
        self.writing = False

    # -- plumbing -------------------------------------------------------------

    @property
    def _guidance(self) -> str:
        """Standing instructions and the user's steering so far: read at each
        stage, so a message typed mid-run shapes the stages after it."""

        return self._guidance_of() if self._guidance_of is not None else ""

    @property
    def question(self) -> str:
        """What is researched: once routed, with what it leaned on written out."""

        return self._question

    @property
    def credits(self) -> int:
        return self._credits

    def so_far(self) -> str:
        """What a run stopped while it was writing had put on screen, with the
        sources its numbers name; empty when nothing was written yet."""

        text = "".join(self._written).strip()
        return f"{text}\n\n{self._citing}".strip() if text else ""

    def write_now(self) -> bool:
        """Stop gathering and write from what has been found (ADR-058)."""

        before = "wave2" if "wave2" in self._preset.ends else "evidence"
        return self._clock.hurry(self._ends(before))

    async def close(self) -> None:
        """End the lookups still under way: Stop, or a run that did not need
        them, leaves nothing of itself running."""

        lookups = [task for task in (self._library_task, self._early_task) if task]
        for task in lookups:
            task.cancel()
        await asyncio.gather(*lookups, return_exceptions=True)

    def _ends(self, stage: str) -> float:
        return self._preset.ends[stage]

    def _span(self, before: str, stage: str) -> float:
        """How long ``stage`` has: from the end of ``before`` to its own end."""

        return self._ends(stage) - self._ends(before)

    def _between(self, before: str, stage: str, share: float) -> float:
        """A point ``share`` of the way through ``stage``'s window. Inner
        deadlines are shares, not seconds, so the timeline scales as a whole."""

        return self._ends(before) + share * self._span(before, stage)

    def _stage(self, stage: str, label: str, status: str = "started") -> None:
        self._hooks.update(
            "stage",
            {
                "stage": stage,
                "label": label,
                "status": status,
                "elapsed_s": round(self._clock.elapsed(), 1),
            },
        )

    async def _ask(
        self,
        system: str,
        prompt: str,
        *,
        role: Role = "worker",
        max_tokens: int,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        started = time.monotonic()
        reply = await self._hooks.ask(
            system, prompt, role=role, max_tokens=max_tokens, on_text=on_text
        )
        seconds = time.monotonic() - started
        if reply and seconds > 0.3:
            # Prompt reading is in there too, so this underestimates the rate:
            # the writer then aims a little short, never long.
            self._tps.append((len(reply) / 4) / seconds)
        return reply

    def _tokens_per_second(self) -> float:
        if self._tps:
            return max(5.0, sorted(self._tps)[len(self._tps) // 2])
        return _DEFAULT_TPS["local" if self._local else "api"]

    def _write_budget(self, seconds: float, most: int) -> int:
        """Output tokens a write can produce in ``seconds`` at the measured rate."""

        return int(max(220, min(most, self._tokens_per_second() * seconds * 0.85)))

    def _afford(self, credits: int) -> bool:
        return self._credits + credits <= self._preset.tavily_credits

    def _over_spend(self) -> bool:
        """At the user's spending cap. A cap of 0 means "spend nothing": a run
        on a local or free model has spent nothing and carries on."""

        spent = self._hooks.spent_usd()
        return spent > 0 and spent >= self._preset.max_cost_usd

    async def _may_search(self, label: str, queries: list[str]) -> bool:
        """Whether this round of searches may run: always, unless web search is
        set to Ask, when the user sees the round's queries first (ADR-057). A
        declined round reads nothing from the web either."""

        if self._search is None and not self._network:
            return False
        if self._approve_round is None:
            return True
        shown = list(dict.fromkeys(query.strip() for query in queries if query.strip()))
        with self._clock.paused():
            allowed = await self._approve_round(label, shown[:12])
        self._read_web = allowed
        if not allowed:
            self._declined = True
        return allowed

    # -- shared stages ----------------------------------------------------------

    def _with_subject(self) -> str:
        """The question as it is when no model has written it out in time."""

        if self._earlier is None:
            return self._question
        return with_subject(self._question, self._earlier)

    async def _standing_alone(self, earlier: Earlier) -> str:
        """The question written out by the task's own model, which has the chat. When
        that also routes, and is not a local one, it does both in one call."""

        async def ask() -> str:
            reply = await self._ask(
                STANDALONE_SYSTEM,
                f"Conversation so far:\n{earlier.text}\n\n"
                f"The user's message: {self._question}",
                role="reasoner" if self._chat_apart else "worker",
                max_tokens=160,
            )
            written = one_question(reply, self._question)
            if is_still_asked(written, self._question, earlier):
                return written
            return self._with_subject()

        return await run_stage(
            self._clock,
            "route",
            # Reading the chat takes a CPU most of the routing's own time.
            2 * self._ends("route"),
            ask,
            self._with_subject,
            self._cancel,
        )

    async def _route(self, ends_at: float, earlier: Earlier | None = None) -> Route:
        if self._local:
            # On a local model the router's call took most of its 4 s and often
            # fell back to the heuristic route anyway; take it at once.
            return heuristic_route(self._question)
        if earlier is None:
            system, about, most = ROUTE_SYSTEM, "", 120
            fallback = heuristic_route(self._question)
        else:
            system, most = ROUTE_SYSTEM + FOLLOW_UP_RULE, 300
            about = f"Conversation so far:\n{earlier.text}\n\n"
            subject = self._with_subject()
            fallback = heuristic_route(subject)
            fallback.question = subject

        async def ask() -> Route:
            reply = await self._ask(
                system,
                f"{about}Question: {self._question}{self._guidance}",
                max_tokens=most,
            )
            route = parse_route(reply, self._question)
            if (
                route is not None
                and earlier is not None
                and route.question
                and not is_still_asked(route.question, self._question, earlier)
            ):
                # What it would search for is about something else as well.
                route.question, route.queries = fallback.question, fallback.queries
            return route or fallback

        return await run_stage(
            self._clock, "route", ends_at, ask, lambda: fallback, self._cancel
        )

    async def _library(self, route: Route) -> list[Candidate]:
        days = FRESHNESS_DAYS[route.freshness]
        rows = await self._hooks.library(
            keywords(self._question), time.time() - days * 86_400
        )
        return [
            Candidate(
                url=url,
                title=title,
                text=passage,
                published=published,
                origin="library",
                query="library",
                engine_rank=index,
            )
            for index, (url, title, passage, published) in enumerate(rows)
        ]

    async def _one_search(
        self,
        query: str,
        *,
        filters: SearchFilters,
        max_results: int,
        timeout_s: float,
    ) -> list[Candidate]:
        if self._search is None:
            return []
        credits = _CREDITS.get(filters.depth or "basic", 1)
        if not self._afford(credits):
            return []
        self._credits += credits
        self._searches += 1
        self._queries.append(query)
        try:
            results = await bounded(
                search_with(
                    self._search, query, max_results=max_results, filters=filters
                ),
                timeout_s,
            )
        except SearchError as exc:
            self._hooks.update("search_error", {"query": query, "error": str(exc)})
            return []
        if results is None and timeout_s > 0:
            self._hooks.update(
                "search_error",
                {"query": query, "error": "The search did not answer in time."},
            )
        return [
            Candidate(
                url=item.url,
                title=item.title,
                text=item.snippet,
                published=item.published,
                origin="web",
                query=query,
                engine_rank=index,
            )
            for index, item in enumerate(results or [])
        ]

    async def _papers(self, query: str, timeout_s: float) -> list[Candidate]:
        """Scholarly search without a key: OpenAlex, then arXiv when OpenAlex has
        nothing or its small daily allowance is used up."""

        if not self._network or not self._read_web:
            return []
        for source in ("openalex", "arxiv"):
            try:
                papers = await bounded(
                    scholarly.PAPER_SOURCES[source](query, 5, None), timeout_s
                )
            except scholarly.SourceUnavailable:
                continue
            papers = [paper for paper in papers or [] if paper.abstract]
            if papers:
                self._queries.append(f"{source}: {query}")
                return [
                    Candidate(
                        url=paper.url,
                        title=paper.title,
                        text=paper.as_document(),
                        published=paper.published,
                        origin="paper",
                        query=query,
                        engine_rank=index,
                    )
                    for index, paper in enumerate(papers)
                ]
        return []

    async def _extract(
        self, targets: list[Candidate], query: str, *, chunks: int, timeout_s: float
    ) -> int:
        """Fill ``extracted`` for these pages: Tavily extract when the search
        provider has it, else read them here. Returns how many were read."""

        if not targets or timeout_s <= 0.5 or not self._read_web:
            return 0
        extractor = extractor_of(self._search)
        read = 0
        started = time.monotonic()
        if extractor is not None and self._afford(math.ceil(len(targets) / 5)):
            pages = await self._extracted_by(
                extractor, targets, query, chunks=chunks, timeout_s=timeout_s
            )
            if pages is not None:
                for item in targets:
                    content = pages.get(item.url)
                    if content and len(content) > len(item.text):
                        item.extracted = content
                        read += 1
                return read
            # The service refused (no credits left, a bad key, rate limited):
            # read the pages here instead, in the time that is left.
            timeout_s -= time.monotonic() - started
            if timeout_s <= 0.5:
                return 0

        async def local(item: Candidate) -> None:
            nonlocal read
            text = await self._hooks.read_page(item.url, timeout_s)
            if text and len(text) > len(item.text):
                item.extracted = text[:20_000]
                read += 1

        await asyncio.gather(*(local(item) for item in targets[:3]))
        return read

    async def _extracted_by(
        self,
        extractor: PageExtractor,
        targets: list[Candidate],
        query: str,
        *,
        chunks: int,
        timeout_s: float,
    ) -> dict[str, str] | None:
        """Each page's text from the search service, or None when it failed."""

        self._credits += math.ceil(len(targets) / 5)
        self._extracts += 1
        try:
            pages = await bounded(
                extractor.extract(
                    [item.url for item in targets],
                    query=query,
                    chunks_per_source=chunks,
                    timeout_seconds=max(1.0, timeout_s - 1.0),
                ),
                timeout_s,
            )
        except SearchError as exc:
            self._hooks.update("search_error", {"query": query, "error": str(exc)})
            return None
        return None if pages is None else {page.url: page.content for page in pages}

    async def _split(
        self, question: str, sources: list[Candidate]
    ) -> dict[int, Sentences]:
        """Each source's sentences, by its number. On a thread: a long file of
        the user's takes most of a second, and every other task would wait."""

        texts = [item.best_text for item in sources]

        def split() -> dict[int, Sentences]:
            return {
                index: split_sentences(text, question)
                for index, text in enumerate(texts, start=1)
            }

        return await asyncio.to_thread(split)

    async def _evidence(
        self,
        question: str,
        sources: list[Candidate],
        ends_at: float,
        *,
        per_source: int = 2,
    ) -> list[Evidence]:
        split = await self._split(question, sources)
        floor = floor_evidence(question, sources, split, per_source=per_source)
        if self._local:
            # A local model reads the sources' sentences slower than the stage
            # allows (Standard's 11 s; Deep's 40 s ran out too, live), so the
            # call ended at its deadline with the floor anyway: write from the
            # floor at once (time to first token). Standard keeps one sentence
            # a source: on a CPU the writer reads its prompt at about 80 tokens
            # a second (measured, qwen3.5:2b), so a shorter ledger is a sooner
            # first token.
            if self._preset.name == "standard":
                floor = floor_evidence(question, sources, split, per_source=1)
            return merge(floor, [])
        by_index = dict(enumerate(sources, start=1))
        batches = _batches(list(by_index.items()), self._slots, 4)
        gathered: list[Evidence] = []

        async def one(batch: list[tuple[int, Candidate]]) -> list[Evidence]:
            reply = await self._ask(
                EVIDENCE_SYSTEM,
                evidence_prompt(question, batch, split),
                max_tokens=400,
            )
            return parse_evidence(reply, by_index, split, [])

        async def all_batches() -> list[Evidence]:
            gate_ = asyncio.Semaphore(self._slots)

            async def guarded(batch: list[tuple[int, Candidate]]) -> None:
                async with gate_:
                    try:
                        gathered.extend(await one(batch))
                    except RunStopped:
                        raise
                    except Exception:
                        _log.warning("Evidence batch failed", exc_info=True)

            await asyncio.gather(*(guarded(batch) for batch in batches))
            return gathered

        model = await run_stage(
            self._clock,
            "evidence",
            ends_at,
            all_batches,
            # What came back before the deadline still counts.
            lambda: list(gathered),
            self._cancel,
        )
        return merge(floor, model)

    async def _write(
        self,
        system: str,
        prompt: str,
        ends_at: float,
        *,
        role: Role,
        most_tokens: int,
        numbers: dict[int, int],
        stream: bool,
    ) -> tuple[str, bool]:
        """Write until ``ends_at``; streamed to the user with citations already
        numbered. Returns the raw draft (with [E#] tags) and whether it was cut
        off by the clock."""

        window = self._clock.until(ends_at)
        budget = self._write_budget(window, most_tokens)
        parts: list[str] = []
        citations = CitationStream(numbers)

        def on_text(delta: str) -> None:
            parts.append(delta)
            if stream:
                shown = citations.feed(delta)
                if shown:
                    self._written.append(shown)
                    self._hooks.write(shown)

        async def work() -> str:
            return await self._ask(
                system, prompt, role=role, max_tokens=budget, on_text=on_text
            )

        cut = False

        def partial() -> str:
            nonlocal cut
            cut = True
            return "".join(parts)

        draft = await run_stage(
            self._clock, "write", ends_at, work, partial, self._cancel
        )
        if stream:
            rest = citations.flush()
            if rest:
                self._written.append(rest)
                self._hooks.write(rest)
        return draft or "".join(parts), cut

    def _say(self, text: str) -> None:
        """Text after the written answer: notes, sources, the check."""

        self._written.append(text)
        self._hooks.write(text)

    async def _keep(self, ledger: list[Evidence], sources: list[Candidate]) -> None:
        """Register what the answer rests on, so follow-ups, the report and its
        exports find it like any other evidence."""

        by_url = {item.url: item for item in sources}
        registered: dict[str, Source] = {}
        for item in ledger:
            candidate = by_url.get(item.url)
            if candidate is None:
                continue
            source = registered.get(item.url) or self._already_read(candidate)
            if source is not None:
                registered[item.url] = source
            else:
                source = self._notes.register_source(
                    candidate.url,
                    candidate.best_text,
                    title=candidate.title,
                    meta=SourceMeta(
                        published_at=candidate.published,
                        kind=_source_kind(candidate),
                    ),
                )
                registered[item.url] = source
                await self._hooks.persist(source, None)
            note = self._notes.add(
                item.claim,
                source.url,
                excerpt=item.quote,
                locator=candidate.title,
                question=self._question,
            )
            await self._hooks.persist(source, note)

    def _already_read(self, candidate: Candidate) -> Source | None:
        """The page as this run already read and stored it (fetch_page stores
        what it reads), so it is not stored, or announced, twice."""

        existing = self._notes.source_for(candidate.url)
        text = candidate.best_text
        if (
            existing is not None
            and text
            and self._notes.source_fetched_this_run(existing)
            # A file or an earlier page is held here in full; the candidate may
            # carry only its beginning, and must not replace it.
            and len(existing.content) >= len(text)
            and existing.content[:2_000] == text[:2_000]
        ):
            return existing
        return None

    def _sources_section(
        self, ledger: list[Evidence], order: list[str], sources: list[Candidate]
    ) -> str:
        by_url = {item.url: item for item in sources}
        lines = ["## Sources", ""]
        for number, url in enumerate(order, start=1):
            item = by_url.get(url)
            # On one line: a line break in a page's title would split its entry.
            title = " ".join((item.title if item else "").split()) or host_of(url)
            if url.startswith("attachment:"):
                lines.extend([f"[{number}] {title} — your file.", ""])
                continue
            details = " · ".join(
                part
                for part in (
                    host_of(url),
                    TIER_LABEL.get(item.tier if item else tier_of(url), ""),
                    (item.published or "")[:10] if item else "",
                )
                if part
            )
            lines.append(f"[{number}] {title} — {details}. <{url}>")
            lines.append("")
        return "\n".join(lines).rstrip() + "\n"

    def _confidence(self, ledger: list[Evidence], sources: list[Candidate]) -> str:
        """What the answer rests on, in one plain sentence."""

        cited = {item.url for item in ledger}
        read = {
            item.url
            for item in sources
            if item.url in cited and (item.extracted or item.origin == "user")
        }
        sites = len({host_of(url) for url in cited if url.startswith("http")})
        count, part = len(cited), len(cited) - len(read)
        based = f"Based on {count} source{'s' if count != 1 else ''}"
        if count > 1 and sites:
            based += f" from {sites} sites" if sites > 1 else " from one site"
        excerpts = "an excerpt" if part == 1 else "excerpts"
        if not part:
            how = ", read in full" if count == 1 else ", all read in full"
        elif not read:
            how = f", seen only as {excerpts}"
        else:
            how = f": {len(read)} read in full, {part} only as {excerpts}"
        return f"**Confidence:** {based}{how}."

    # -- entry points ---------------------------------------------------------------

    async def route(self) -> Route:
        """S0/D0: route the question, with the library lookup alongside."""

        self._stage("route", "Reading the question")
        heuristic = heuristic_route(self._question)
        leans_on = self._leans_on(heuristic)
        if leans_on is not None and (self._local or self._chat_apart):
            self._question = await self._standing_alone(leans_on)
            heuristic = heuristic_route(self._question)
            leans_on = None
        if leans_on is None:
            self._library_task = asyncio.ensure_future(self._library(heuristic))
        # A conversation that already holds evidence may be asking a follow-up
        # it answers; no search is spent before the router has said.
        earlier = any(note.excerpt for note in self._notes.all())
        if (
            heuristic.mode == "research"
            and self._search is not None
            and self._approve_round is None
            and not self._local
            and not earlier
            and leans_on is None
        ):
            # The question itself is searched while the router decides, so the
            # first results are in when the route is: the answer starts sooner.
            self._early_task = asyncio.ensure_future(
                self._one_search(
                    self._question,
                    filters=SearchFilters(depth="fast", chunks_per_source=3),
                    max_results=6,
                    timeout_s=5.0,
                )
            )
        route = await self._route(self._ends("route"), leans_on)
        if leans_on is not None:
            self._question = route.question or self._question
            if route.mode == "research":
                self._library_task = asyncio.ensure_future(self._library(route))
        self._output = report_shape(self._output, self._question, route.intent)
        self._hooks.update(
            "route",
            {
                "mode": route.mode,
                "intent": route.intent,
                "freshness": route.freshness,
                "queries": route.queries,
            },
        )
        if route.mode != "research":
            if self._library_task is not None:
                self._library_task.cancel()
            if self._early_task is not None:
                self._early_task.cancel()
                self._early_task = None
        return route

    def _leans_on(self, heuristic: Route) -> Earlier | None:
        """The chat above, when the question may not be understood without it."""

        if heuristic.mode == "chat" or len(self._question) > LEANING_CHARS:
            return None
        return self._earlier if points_back(self._question) else None

    def add_sources(
        self, candidates: list[Candidate], unread: Sequence[str] = ()
    ) -> None:
        self._user.extend(candidates)
        self._unread.extend(unread)

    async def _early_results(self) -> list[Candidate]:
        """The question's own search, started during routing."""

        task = self._early_task
        if task is None or self._early_read:
            return []
        self._early_read = True
        try:
            wait = max(0.1, self._clock.until(self._ends("search")))
            return await bounded(asyncio.shield(task), wait) or []
        except asyncio.CancelledError:
            if not task.cancelled():
                # The run itself is being stopped, not only this search.
                raise
            return []
        except Exception:
            _log.warning("The question's own search failed", exc_info=True)
            return []

    async def _library_results(self) -> list[Candidate]:
        task = self._library_task
        if task is None:
            return []
        try:
            return await bounded(asyncio.shield(task), 0.5) or []
        except asyncio.CancelledError:
            if not task.cancelled():
                raise
            return []
        except Exception:
            # Earlier pages are a bonus; the run does not depend on them.
            _log.warning("Looking up earlier pages failed", exc_info=True)
            return []

    async def answer_from(
        self, route: Route, pairs: list[tuple[Evidence, Candidate]]
    ) -> EngineResult:
        """A follow-up the evidence already collected answers: write from it."""

        ledger = _renumber([evidence for evidence, _ in pairs])
        sources = list({candidate.url: candidate for _, candidate in pairs}.values())
        return await self._finish_standard(route, sources, ledger)

    # -- Standard -----------------------------------------------------------------

    async def standard(self, route: Route) -> EngineResult:
        question = self._question

        self._stage("search", "Searching the web")
        if self._local:
            # The local model is idle while the web is searched: it reads the
            # writer's instructions now, and the answer starts from its cache.
            self._hooks.warm(WRITE_SYSTEM, "worker")
        allowed = await self._may_search(
            "Search the web for this question", [question, *route.queries]
        )
        filters = SearchFilters(
            depth="fast",
            chunks_per_source=3,
            topic=route.topic,
            recency=route.time_range,
        )
        search_window = self._clock.until(self._ends("search"))
        early = self._early_task is not None
        asked = question.strip().lower()
        queries = [
            query
            for query in route.queries
            if not (early and query.strip().lower() == asked)
        ][: 2 if early else 3]
        searches = [
            self._one_search(
                query, filters=filters, max_results=6, timeout_s=min(8.0, search_window)
            )
            for query in (queries if allowed else [])
        ]
        if early:
            searches.append(self._early_results())
        if route.scholarly and allowed:
            searches.append(self._papers(question, min(5.0, search_window)))
        found = await _gather_until(self._clock, self._ends("search"), searches)
        library = await self._library_results()
        candidates = [
            *self._user,
            *(item for batch in found for item in batch),
            *library,
        ]

        self._stage("gate", "Ranking sources")
        ranked = await run_stage(
            self._clock,
            "gate",
            self._ends("gate"),
            lambda: gate(
                question,
                candidates,
                keep=self._preset.keep,
                freshness_days=None
                if route.freshness == "any"
                else FRESHNESS_DAYS[route.freshness],
                reranker=self._reranker,
            ),
            lambda: GateResult(candidates[: self._preset.keep]),
            self._cancel,
        )
        self._rejected.extend(ranked.rejected)
        sources = ranked.kept
        self._announce_sources(sources, ranked.ranking)

        self._stage("evidence", "Reading the best sources")
        # Moderate depth (ADR-058): the best few pages are read in full, not
        # only their snippets, before the evidence is taken from them.
        to_read = [item for item in sources if item.origin == "web"][
            : self._preset.read_full
        ]
        extract_task = (
            asyncio.ensure_future(
                self._extract(to_read, question, chunks=3, timeout_s=12.0)
            )
            if to_read and self._read_web
            else None
        )
        if extract_task is not None:
            await bounded(
                extract_task,
                min(13.0, self._clock.until(self._between("gate", "evidence", 0.5))),
            )
        ledger = await self._evidence(question, sources, self._ends("evidence"))
        if thin(ledger) and extract_task is None and sources:
            await self._extract(
                sources[:3],
                question,
                chunks=3,
                timeout_s=min(
                    6.0, self._clock.until(self._between("evidence", "write", 0.2))
                ),
            )
            split = await self._split(question, sources)
            ledger = merge(floor_evidence(question, sources, split), [])
        self._hooks.update(
            "evidence",
            {"count": len(ledger), "domains": len({host_of(e.url) for e in ledger})},
        )
        return await self._finish_standard(route, sources, ledger)

    async def _finish_standard(
        self, route: Route, sources: list[Candidate], ledger: list[Evidence]
    ) -> EngineResult:
        question = self._question
        self.writing = True
        if not ledger:
            return await self._no_evidence(route)
        numbers, order = source_numbers(ledger)
        self._citing = self._sources_section(ledger, order, sources)
        report = self._output in REPORT_FORMATS
        words = 450 if report else 300
        self._stage("write", "Writing the answer")
        prompt = (
            f"Question: {question}{self._guidance}\n\n"
            f"{shape(self._output, words)}\n\nEvidence ledger:\n"
            f"{ledger_text(ledger, numbers)}"
        )
        draft, cut = await self._write(
            WRITE_SYSTEM,
            prompt,
            self._ends("write"),
            role="worker",
            most_tokens=900 if report else 600,
            numbers=numbers,
            stream=True,
        )
        if not draft.strip():
            # Evidence is in but the model wrote nothing: answer from the
            # evidence itself rather than claim no source could be read.
            draft = self._from_sources(ledger)
            self._say(cite(draft, numbers))

        self._stage("verify", "Checking the answer")
        found = check(draft, ledger)
        self._hooks.update("verification", found.as_dict())

        self._stage("deliver", "Adding sources")
        await self._keep(ledger, sources)
        tail = "\n\n"
        if cut:
            tail += "*This answer was cut short; the sources below are complete.*\n\n"
        tail += check_note(found) + " " + self._confidence(ledger, sources)
        tail += self._unread_note() + "\n\n"
        tail += self._sources_section(ledger, order, sources)
        self._say(tail)
        chat = "".join(self._written)
        return self._result(
            route, chat, chat, ledger, order, sources, found, stopped=cut
        )

    # -- Deep -----------------------------------------------------------------------

    async def deep(self, route: Route) -> EngineResult:
        question = self._question
        self._stage("plan", "Planning the research")
        plan = await self._plan(route)
        self._hooks.update(
            "plan",
            {
                "sub_questions": [
                    {"id": i, "text": s.question} for i, s in enumerate(plan, 1)
                ]
            },
        )

        self._stage("search", "Searching the web")
        if self._local:
            # As in Standard: the model reads its next instructions while the
            # web is searched. In a report format that is the summary's.
            if self._output in REPORT_FORMATS:
                self._hooks.warm(SUMMARY_SYSTEM, "reasoner")
            else:
                self._hooks.warm(WRITE_SYSTEM, "worker")
        wave = (
            await self._wave_one(route, plan)
            if await self._may_search(
                "Search the web for each part of the question",
                [query for sub in plan for query in sub.queries[:2]],
            )
            else []
        )
        library = await self._library_results()
        early = await self._early_results()
        candidates = [*self._user, *wave, *early, *library]

        self._stage("triage", "Ranking and choosing what to read")
        ranked = await run_stage(
            self._clock,
            "gate",
            self._between("search", "triage", 0.4),
            lambda: gate(
                question,
                candidates,
                keep=self._preset.keep,
                freshness_days=None
                if route.freshness == "any"
                else FRESHNESS_DAYS[route.freshness],
                reranker=self._reranker,
            ),
            lambda: GateResult(candidates[: self._preset.keep]),
            self._cancel,
        )
        self._rejected.extend(ranked.rejected)
        sources = ranked.kept
        self._announce_sources(sources, ranked.ranking)
        to_extract = await self._triage(sources)

        self._stage("lanes", "Reading pages in full")
        await self._lanes(plan, sources, to_extract)

        self._stage("read", "Extracting evidence")
        ledger = await self._read(plan, sources)
        brief = self._interim_brief(plan, ledger)
        self._hooks.update("brief", {"markdown": brief})

        summary: str | None = None
        if self._local and self._output in REPORT_FORMATS and ledger:
            # On a local model the report takes most of the run, and a summary
            # written after it began at 130-140 s (live, qwen3.5:2b). It is
            # written now from the best of the first wave's evidence; the
            # report reads all of it. Gaps filled later only append to the
            # ledger, so the summary's citation numbers stay right.
            numbers, order = source_numbers(ledger)
            self._citing = self._sources_section(ledger, order, sources)
            summary = await self._summary(
                _best(question, ledger, 8), numbers, self._ends("read")
            )

        reflection: dict[str, Any] = {}
        rounds = max(1, self._preset.gap_rounds)
        start, span = self._ends("read"), self._span("read", "wave2")
        for round_ in range(rounds):
            # Up to three rounds of finding gaps and searching again (ADR-058),
            # each in its share of the window; a round with nothing new ends it.
            if self._over_spend() or self._clock.past_hard_stop:
                break
            round_ends = start + span * (round_ + 1) / rounds
            self._stage(
                "reflect",
                "Looking for gaps" if round_ == 0 else "Looking for gaps again",
            )
            reflection = await self._reflect(
                plan, ledger, start + span * (round_ + 0.3) / rounds
            )
            gaps = [
                item for item in reflection.get("gaps", []) if isinstance(item, dict)
            ]
            if not gaps or not await self._may_search(
                "Search again to fill the gaps found",
                [str(gap.get("query") or gap.get("q") or "") for gap in gaps[:4]],
            ):
                break
            self._stage("wave2", "Filling the gaps")
            more = await self._wave_two(
                route, gaps, sources, start + span * (round_ + 0.7) / rounds, round_ends
            )
            if not more:
                break
            extra = await self._evidence(question, more, round_ends, per_source=2)
            sources = [*sources, *more]
            ledger = _renumber([*ledger, *extra])
        return await self._finish_deep(
            route, plan, sources, ledger, reflection, summary
        )

    async def _plan(self, route: Route) -> list[SubPlan]:
        fallback = heuristic_plan(self._question, route)
        # The model plans on a local model too (ADR-058): its sub-questions
        # are what makes Deep deep. The heuristic plan is the fallback only.

        async def ask() -> list[SubPlan]:
            reply = await self._ask(
                PLAN_SYSTEM,
                f"Question: {self._question}{self._guidance}\n"
                f"Intent: {route.intent}; freshness: {route.freshness}",
                role="reasoner",
                # Four to six sub-questions with their searches: 380 tokens cut
                # the plan short on qwen3.5:2b (live, 2026-11-09), so the call
                # failed and the heuristic plan stood in every time.
                max_tokens=900,
            )
            return parse_plan(reply, self._question) or fallback

        return await run_stage(
            self._clock, "plan", self._ends("plan"), ask, lambda: fallback, self._cancel
        )

    async def _wave_one(self, route: Route, plan: list[SubPlan]) -> list[Candidate]:
        window = self._clock.until(self._ends("search"))
        calls: list[Callable[[], Awaitable[list[Candidate]]]] = []
        for sub in plan:
            for index, query in enumerate(sub.queries[:2]):
                depth = sub.depth if index == 0 else "fast"
                calls.append(
                    partial(
                        self._one_search,
                        query,
                        filters=SearchFilters(
                            depth=depth,
                            chunks_per_source=3,
                            topic=route.topic,
                            recency=route.time_range,
                        ),
                        max_results=8,
                        timeout_s=min(8.0 if depth == "advanced" else 6.0, window),
                    )
                )
            if sub.vertical == "scholarly" or route.scholarly:
                calls.append(partial(self._papers, sub.question, min(6.0, window)))
        found = await _gather_until(
            self._clock, self._ends("search"), [call() for call in calls[:14]]
        )
        return [item for batch in found for item in batch]

    async def _triage(self, sources: list[Candidate]) -> list[Candidate]:
        """Which pages need reading in full; the rest stay snippet-level."""

        most = self._preset.read_full
        fallback = [item for item in sources if item.origin == "web"][:most]
        if self._over_spend() or self._local:
            # A local model took 17 s of the 10 s stage (live); the gate's
            # ranking chooses the pages instead.
            return fallback
        listing = "\n".join(
            f"{index}. {item.title} ({item.host}): {item.text[:300]}"
            for index, item in enumerate(sources, start=1)
        )

        async def ask() -> list[Candidate]:
            reply = await self._ask(
                "For each numbered source, decide whether answering the question "
                "needs its full text. Reply with ONE JSON object only: "
                f'{{"read":[1,4,5]}} listing at most {most} numbers.',
                f"Question: {self._question}\n\nSources:\n{listing}",
                max_tokens=60,
            )
            numbers = re.findall(r"\d+", reply.split("read", 1)[-1])
            chosen = [
                sources[int(n) - 1]
                for n in dict.fromkeys(numbers)
                if 1 <= int(n) <= len(sources) and sources[int(n) - 1].origin == "web"
            ]
            return chosen[:most] or fallback

        return await run_stage(
            self._clock,
            "triage",
            self._ends("triage"),
            ask,
            lambda: fallback,
            self._cancel,
        )

    async def _lanes(
        self, plan: list[SubPlan], sources: list[Candidate], to_extract: list[Candidate]
    ) -> None:
        """D4: extract (two calls of at most five pages), then chase links to
        primary sources found in what was read. A PDF is read like any page:
        by Tavily's extract, or locally by fetch_page's isolated PDF reader."""

        ends = self._ends("lanes")
        batches = [to_extract[at : at + 5] for at in range(0, len(to_extract), 5)]

        async def extract_all() -> None:
            await asyncio.gather(
                *(
                    self._extract(
                        batch,
                        plan[index].question if index < len(plan) else self._question,
                        chunks=5,
                        timeout_s=min(10.0, self._clock.until(ends)),
                    )
                    for index, batch in enumerate(batches)
                    if batch
                )
            )
            chase = _primary_links(sources)
            if chase and self._clock.until(ends) > 0.3 * self._span("triage", "lanes"):
                extra = [
                    Candidate(
                        url=url, title=host_of(url), text="", origin="web", tier="T1"
                    )
                    for url in chase[:5]
                ]
                if await self._extract(
                    extra,
                    self._question,
                    chunks=5,
                    timeout_s=self._clock.until(ends) * 0.9,
                ):
                    sources.extend(item for item in extra if item.extracted)

        await run_stage(
            self._clock, "lanes", ends, extract_all, lambda: None, self._cancel
        )

    async def _read(
        self, plan: list[SubPlan], sources: list[Candidate]
    ) -> list[Evidence]:
        """D5: per sub-question, the best chunks by BM25 then the reranker,
        and evidence from them."""

        chunks = [
            _Chunk(item, piece)
            for item in sources
            for piece in _chunks(
                item.best_text,
                most=_USER_CHUNKS if item.origin == "user" else _PAGE_CHUNKS,
            )
        ]
        index = _BM25([chunk.text for chunk in chunks])
        picked: dict[str, Candidate] = {}
        for sub in plan:
            hits = index.top(sub.question + " " + " ".join(sub.queries), 12)
            ordered = [chunks[i] for i in hits]
            if self._reranker is not None and self._reranker.ready and ordered:
                scores = await self._reranker.scores(
                    sub.question, [chunk.text for chunk in ordered]
                )
                if scores is not None:
                    ordered = [
                        chunk
                        for _, chunk in sorted(
                            zip(scores, ordered, strict=True),
                            key=lambda pair: pair[0],
                            reverse=True,
                        )
                    ]
            for chunk in ordered[:7]:
                key = chunk.candidate.url
                current = picked.get(key)
                text = (
                    chunk.text if current is None else f"{current.text}\n{chunk.text}"
                )
                most = (
                    _USER_READ_CHARS
                    if chunk.candidate.origin == "user"
                    else _PAGE_READ_CHARS
                )
                picked[key] = Candidate(
                    url=chunk.candidate.url,
                    title=chunk.candidate.title,
                    text=text[:most],
                    published=chunk.candidate.published,
                    origin=chunk.candidate.origin,
                    tier=chunk.candidate.tier,
                    score=chunk.candidate.score,
                )
        # No passage shares a word with the plan when the pages are in another
        # script: the evidence is then taken from the pages as they are ranked.
        ranked = sorted(
            picked.values() or sources, key=lambda item: item.score, reverse=True
        )
        # What the user gave is read whatever ranks above it (B-335, ADR-034).
        own = [picked.get(item.url, item) for item in sources if item.origin == "user"]
        found = [item for item in ranked if item.origin != "user"]
        readable = [*own, *found[: max(0, 16 - len(own))]]
        return await self._evidence(self._question, readable, self._ends("read"))

    def _from_sources(self, ledger: list[Evidence]) -> str:
        """The answer when the model wrote nothing (failed, rate-limited or
        out of time) but evidence is in: the sources' own sentences, tagged
        like a written draft. Built by code, so it claims no more than they say."""

        return (
            "*The model did not write an answer, so here is what the "
            "sources say, in their own words.*\n\n" + self._quotes(ledger)
        )

    def _quotes(self, ledger: list[Evidence]) -> str:
        """The six entries that best fit the question, quoted and tagged; a
        sentence two sources share (or one page gave twice) is listed once
        (B-184)."""

        best: list[Evidence] = []
        seen: set[str] = set()
        for item in sorted(
            ledger,
            key=lambda item: relevance_score(self._question, item.quote),
            reverse=True,
        ):
            key = re.sub(r"[^\w]+", " ", item.quote.casefold()).strip()[:300]
            if key in seen:
                continue
            seen.add(key)
            best.append(item)
            if len(best) == 6:
                break
        return "\n".join(f"- “{item.quote[:400]}” [{item.tag}]" for item in best)

    def _interim_brief(self, plan: list[SubPlan], ledger: list[Evidence]) -> str:
        """At about 82 s: what the evidence says so far, built by code."""

        numbers, _ = source_numbers(ledger)
        lines = ["## Interim brief", ""]
        for sub in plan:
            related = sorted(
                ledger,
                key=lambda item: relevance_score(sub.question, item.quote),
                reverse=True,
            )[:3]
            if not related:
                continue
            lines.append(f"**{sub.question}**")
            for item in related:
                lines.append(f"- {item.claim[:240]} [{numbers[item.id]}]")
            lines.append("")
        return "\n".join(lines).rstrip()

    async def _reflect(
        self, plan: list[SubPlan], ledger: list[Evidence], ends_at: float
    ) -> dict[str, Any]:
        coverage = "\n".join(
            f"- {sub.question}: {_covering(sub.question, ledger)} evidence items"
            for sub in plan
        )
        domains = Counter(host_of(item.url) for item in ledger)

        async def ask() -> dict[str, Any]:
            reply = await self._ask(
                "You review research coverage. Reply with ONE JSON object only: "
                '{"gaps":[{"q":"what is missing","query":"a web search for it"}],'
                '"conflicts":["…"],"stale":["…"]} with at most 4 gaps; an empty '
                "gaps list when coverage is enough.",
                f"Question: {self._question}{self._guidance}\n"
                f"Coverage:\n{coverage}\n"
                f"Domains: {dict(domains.most_common(8))}",
                role="reasoner",
                # Room for four gaps and their searches; a cut reply fails the
                # stage, and the gap rounds would silently never run.
                max_tokens=500,
            )
            return prompts.parse_json_object(reply)

        result = await run_stage(
            self._clock,
            "reflect",
            ends_at,
            ask,
            lambda: dict[str, Any](),
            self._cancel,
        )
        # A model may answer "gaps": null, or a sentence instead of a list.
        for key in ("gaps", "conflicts", "stale"):
            if not isinstance(result.get(key), list):
                result[key] = []
        self._hooks.update(
            "reflection",
            {
                "gaps": [
                    str(g.get("q", "")) for g in result["gaps"] if isinstance(g, dict)
                ],
                "conflicts": [str(c) for c in result["conflicts"]][:5],
            },
        )
        return result

    async def _wave_two(
        self,
        route: Route,
        gaps: list[dict[str, Any]],
        known: list[Candidate],
        searched_by: float,
        ends_at: float,
    ) -> list[Candidate]:
        trusted = sorted({item.host for item in known if item.tier in {"T1", "T2"}})
        filters = SearchFilters(
            depth="advanced",
            chunks_per_source=3,
            topic=route.topic,
            recency=route.time_range,
            only_domains=tuple(trusted[:20]) if len(trusted) >= 2 else (),
        )
        window = self._clock.until(ends_at)
        calls = [
            self._one_search(
                str(gap.get("query") or gap.get("q") or ""),
                filters=filters,
                max_results=5,
                timeout_s=min(8.0, window),
            )
            for gap in gaps[:4]
            if str(gap.get("query") or gap.get("q") or "").strip()
        ]
        found = await _gather_until(self._clock, searched_by, calls)
        seen = {normalize_url(item.url) for item in known}
        fresh = [
            item
            for batch in found
            for item in batch
            if normalize_url(item.url) not in seen
        ]
        result = await gate(
            self._question,
            fresh,
            keep=6,
            freshness_days=None,
            reranker=self._reranker,
        )
        await self._extract(
            result.kept[:5],
            self._question,
            chunks=5,
            timeout_s=min(10.0, self._clock.until(ends_at)),
        )
        return result.kept

    async def _finish_deep(
        self,
        route: Route,
        plan: list[SubPlan],
        sources: list[Candidate],
        ledger: list[Evidence],
        reflection: dict[str, Any],
        summary: str | None,
    ) -> EngineResult:
        self.writing = True
        if not ledger:
            return await self._no_evidence(route)
        numbers, order = source_numbers(ledger)
        self._citing = self._sources_section(ledger, order, sources)
        self._stage("write", "Writing the report")
        report_draft, cut = await self._deep_report(ledger, numbers)
        if not report_draft.strip():
            # No section came back: the report is the evidence itself, cited.
            report_draft = "## What the sources say\n\n" + self._from_sources(ledger)

        self._stage("verify", "Checking claims")
        found = check(report_draft, ledger)
        uncited = 0
        if not found.cited:
            # The model wrote without tags: its sentences stay, counted as
            # unverified, and the sources' own words follow them, cited.
            uncited = found.sentences
            report_draft += (
                "\n\n## What the sources say\n\n*The report above names no "
                "source for its sentences; these are the sources' own words.*\n\n"
                + self._quotes(ledger)
            )
            found = check(report_draft, ledger)
        unconfirmed = await self._entail(found, ledger)
        report_body = cite(
            mark(report_draft, unconfirmed, " *(not confirmed by its sources)*"),
            numbers,
        )
        self._hooks.update(
            "verification", {**found.as_dict(), "unconfirmed": len(unconfirmed)}
        )

        self._stage("deliver", "Delivering")
        await self._keep(ledger, sources)
        sources_md = self._sources_section(ledger, order, sources)
        note = (
            check_note(found, len(unconfirmed))
            + (f" {uncited} sentences of the report name no source." if uncited else "")
            + " "
            + self._confidence(ledger, sources)
            + self._unread_note()
        )
        report = (
            f"{report_body.strip()}\n\n## Limitations and confidence\n\n{note}"
            + (" Some sections were cut short." if cut else "")
            + f"\n\n{sources_md}\n{self._methodology()}"
        )

        if self._output in REPORT_FORMATS:
            if summary is None:
                summary = await self._summary(ledger, numbers, self._ends("deliver"))
            if not summary.strip():
                # "## Summary" is on screen already; the evidence fills it.
                self._say(cite(self._from_sources(ledger), numbers))
            # The report card under the answer opens and downloads it.
            self._say("\n\n" + note + "\n\n" + sources_md)
        else:
            self._say(report)
        chat = "".join(self._written)
        follow_ups = [
            str(gap.get("q", ""))
            for gap in reflection.get("gaps", [])
            if isinstance(gap, dict) and gap.get("q")
        ][:3]
        result = self._result(
            route, chat, report, ledger, order, sources, found, stopped=cut
        )
        if uncited:
            result.verification["checked"] += uncited
            result.verification["unsupported"] += uncited
        result.follow_ups = follow_ups
        return result

    async def _deep_report(
        self, ledger: list[Evidence], numbers: dict[int, int]
    ) -> tuple[str, bool]:
        """D8: outline, then sections in parallel; one pass when the model
        takes one request at a time (a local model)."""

        evidence = ledger_text(ledger, numbers)
        guide = shape(
            self._output if self._output in REPORT_FORMATS else "detailed", 1_200
        )
        if self._slots < 2 or self._over_spend():
            self._hooks.update("draft", {"chars": 0})
            if self._local:
                # Live (qwen3.5:2b): with the whole ledger the report ran to
                # 7,000 characters and tagged nothing. A small model keeps the
                # rule when the prompt is shorter and repeats it last.
                evidence = (
                    ledger_text(_best(self._question, ledger, 16), numbers)
                    + "\n\n"
                    + TAG_REMINDER
                )
            return await self._write(
                WRITE_SYSTEM,
                f"Question: {self._question}{self._guidance}\n\n{guide}\n\n"
                f"Evidence ledger:\n{evidence}",
                self._between("wave2", "write", 0.7),
                role="worker",
                most_tokens=2_400,
                numbers=numbers,
                stream=False,
            )

        async def outline() -> list[dict[str, Any]]:
            reply = await self._ask(
                OUTLINE_SYSTEM,
                f"Question: {self._question}{self._guidance}\n\n"
                f"Evidence ledger:\n{evidence}",
                max_tokens=300,
            )
            raw = prompts.parse_json_object(reply).get("sections")
            return [item for item in raw or [] if isinstance(item, dict)][:5]

        sections = await run_stage(
            self._clock,
            "outline",
            self._between("wave2", "write", 0.3),
            outline,
            lambda: list[dict[str, Any]](),
            self._cancel,
        )
        if not sections:
            return await self._write(
                WRITE_SYSTEM,
                f"Question: {self._question}{self._guidance}\n\n{guide}\n\n"
                f"Evidence ledger:\n{evidence}",
                self._between("wave2", "write", 0.7),
                role="worker",
                most_tokens=2_400,
                numbers=numbers,
                stream=False,
            )
        written: dict[int, str] = {}
        gate_ = asyncio.Semaphore(self._slots)
        budget = self._write_budget(
            self._clock.until(self._between("wave2", "write", 0.7)), 700
        )

        async def section(index: int, spec: dict[str, Any]) -> None:
            heading = " ".join(str(spec.get("heading") or "Findings").split())[:120]
            tags = {str(tag).upper() for tag in spec.get("evidence") or []}
            chosen = [item for item in ledger if item.tag in tags] or ledger
            async with gate_:
                try:
                    text = await self._ask(
                        WRITE_SYSTEM,
                        f"Question: {self._question}{self._guidance}\n\n"
                        f"Write only the section '## {heading}' of a research "
                        "report, two to four paragraphs, "
                        f"from this evidence:\n{ledger_text(chosen, numbers)}",
                        max_tokens=budget,
                    )
                except RunStopped:
                    raise
                except Exception:
                    # One section lost to a rate limit is one section short, not
                    # a report without the others; the result says it was cut.
                    _log.warning("A report section failed", exc_info=True)
                    return
            body = text.strip()
            if not body:
                return
            if not body.startswith("#"):
                body = f"## {heading}\n\n{body}"
            written[index] = body

        async def all_sections() -> None:
            await asyncio.gather(*(section(i, s) for i, s in enumerate(sections)))

        await run_stage(
            self._clock,
            "sections",
            self._between("wave2", "write", 0.7),
            all_sections,
            lambda: None,
            self._cancel,
        )
        cut = len(written) < len(sections)
        body = "\n\n".join(written[i] for i in sorted(written))
        return body, cut

    async def _summary(
        self, ledger: list[Evidence], numbers: dict[int, int], ends_at: float
    ) -> str:
        """The chat summary of a Deep report, streamed by the reasoner."""

        self._say("## Summary\n\n")
        draft, _ = await self._write(
            SUMMARY_SYSTEM,
            f"Question: {self._question}\n\nEvidence ledger:\n"
            f"{ledger_text(ledger, numbers)}",
            ends_at,
            role="reasoner",
            most_tokens=350,
            numbers=numbers,
            stream=True,
        )
        return draft

    async def _entail(self, found: Check, ledger: list[Evidence]) -> list[str]:
        """D9: the model judges the risky sentences against their evidence;
        those it cannot confirm are marked in the repair pass."""

        if self._over_spend() or not found.risky:
            return []
        by_id = {item.id: item for item in ledger}
        batch = [
            (index, sentence, [by_id[tag].quote for tag in tags if tag in by_id])
            for index, (sentence, tags) in enumerate(found.risky[:8], start=1)
            if tags
        ]
        if not batch:
            return []

        async def ask() -> dict[int, str]:
            return await self._hooks.judge(batch)

        verdicts = await run_stage(
            self._clock,
            "entailment",
            self._ends("verify"),
            ask,
            lambda: dict[int, str](),
            self._cancel,
        )
        return [
            sentence
            for index, sentence, _ in batch
            if verdicts.get(index) == "unsupported"
        ]

    def _unread_note(self) -> str:
        if not self._unread:
            return ""
        return (
            " Of your own sources, these could not be read: "
            + "; ".join(self._unread)
            + "."
        )

    def _methodology(self) -> str:
        queries = (
            "\n".join(f"- {query}" for query in dict.fromkeys(self._queries))
            or "- (none)"
        )
        rejected = (
            "\n".join(f"- {item.url} — {item.reason}" for item in self._rejected[:15])
            or "- (none)"
        )
        return (
            "## Methodology\n\n"
            f"Searches run:\n{queries}\n\nSources set aside:\n{rejected}\n"
        )

    async def _no_evidence(
        self,
        route: Route,
        *,
        ledger: list[Evidence] | None = None,
        sources: list[Candidate] | None = None,
    ) -> EngineResult:
        """Nothing citeable came back: say so and answer from model knowledge,
        labelled, with no citations."""

        if self._declined:
            reason = "You chose not to search the web for this run."
        elif self._web_off:
            reason = "Web search is off in the chat box, so no source was read."
        elif not self._network:
            reason = "Your permissions deny network tools, so no source was read."
        elif self._search is None:
            reason = "No web search is set up, so no source could be read."
        else:
            reason = "No source could be read and quoted for this question."
        self._say(
            f"> **Model knowledge — not verified.** {reason}{self._unread_note()}\n\n"
        )
        draft, _ = await self._write(
            "Answer the question briefly from general knowledge. Say plainly that "
            "it is not verified against sources, and name the kind of source that "
            "would settle it.",
            f"Question: {self._question}",
            self._preset.hard_stop_s,
            role="worker",
            most_tokens=500,
            numbers={},
            stream=True,
        )
        if not draft.strip():
            # The heading above promises an answer; say that none came.
            self._say(
                "The model did not answer either. Check that it is running in "
                "Settings → Providers & models, then ask again."
            )
        chat = "".join(self._written)
        return EngineResult(
            chat_markdown=chat,
            report_markdown=chat,
            sources=[],
            verification={"checked": 0, "supported": 0, "partial": 0, "unsupported": 0},
            grounded=False,
            timings=self._clock.timings(),
            credits=self._credits,
            searches=self._searches,
            extracts=self._extracts,
            route=route,
            declined=self._declined,
        )

    def _announce_sources(self, sources: list[Candidate], ranking: str) -> None:
        self._hooks.update(
            "sources",
            {
                "ranking": ranking,
                "sources": [
                    {
                        "url": item.url,
                        "title": item.title,
                        "host": item.host,
                        "tier": item.tier,
                        "origin": item.origin,
                    }
                    for item in sources
                ],
            },
        )

    def _result(
        self,
        route: Route,
        chat: str,
        report: str,
        ledger: list[Evidence],
        order: list[str],
        sources: list[Candidate],
        found: Check,
        *,
        stopped: bool,
    ) -> EngineResult:
        by_url = {item.url: item for item in sources}
        listed: list[tuple[int, str, str | None, int]] = []
        for number, url in enumerate(order, start=1):
            source = self._notes.source_for(url)
            if source is None:
                continue
            title = by_url[url].title if url in by_url else source.title
            listed.append((number, url, title, source.id))
        return EngineResult(
            chat_markdown=chat,
            report_markdown=report,
            sources=listed,
            verification={
                "checked": found.cited,
                "supported": found.matched,
                "partial": 0,
                "unsupported": found.cited - found.matched,
            },
            grounded=found.matched > 0,
            declined=self._declined,
            timings=self._clock.timings(),
            credits=self._credits,
            searches=self._searches,
            extracts=self._extracts,
            stopped_at_limit=stopped,
            route=route,
        )


# -- helpers ----------------------------------------------------------------------


async def _gather_until(
    clock: RunClock, ends_at: float, calls: Sequence[Awaitable[list[Candidate]]]
) -> list[list[Candidate]]:
    """Run the calls together; keep what has come back by ``ends_at``."""

    tasks = [asyncio.ensure_future(call) for call in calls]
    if not tasks:
        return []
    pending: set[asyncio.Future[list[Candidate]]] = set(tasks)
    try:
        while pending and clock.until(ends_at) > 0:
            # Woken early when Write now moves the clock past ``ends_at``.
            waker = asyncio.ensure_future(clock.woken().wait())
            watched: set[asyncio.Future[Any]] = {*pending, waker}
            try:
                _, still = await asyncio.wait(
                    watched,
                    timeout=clock.until(ends_at),
                    return_when=asyncio.FIRST_COMPLETED,
                )
            finally:
                waker.cancel()
                await asyncio.gather(waker, return_exceptions=True)
            pending = {task for task in still if task is not waker}
        done = [task for task in tasks if task.done()]
    finally:
        # Past the deadline, or stopped: no search is left running.
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
    results: list[list[Candidate]] = []
    for task in done:
        try:
            results.append(task.result())
        except Exception:
            _log.warning("A research search failed", exc_info=True)
    return results


def _batches(
    items: list[tuple[int, Candidate]], slots: int, most: int
) -> list[list[tuple[int, Candidate]]]:
    """Split the sources into one batch per slot (at most ``most`` batches):
    with one slot, one larger prompt instead of four that would queue."""

    count = max(1, min(most, slots, len(items)))
    return [items[index::count] for index in range(count) if items[index::count]]


def _covering(question: str, ledger: list[Evidence]) -> int:
    return sum(1 for item in ledger if relevance_score(question, item.quote) > 0.2)


def _source_kind(candidate: Candidate) -> str:
    if candidate.url.startswith("attachment:"):
        return "file"
    if candidate.origin == "paper":
        return "paper"
    if candidate.extracted or candidate.origin in {"user", "library"}:
        return "web"
    return "snippet"


def _best(question: str, ledger: list[Evidence], most: int) -> list[Evidence]:
    """The ``most`` entries that best fit the question, in ledger order: a
    shorter prompt for a model that reads it slowly."""

    chosen = sorted(
        ledger, key=lambda item: relevance_score(question, item.quote), reverse=True
    )[:most]
    return [item for item in ledger if item in chosen]


def _renumber(ledger: list[Evidence]) -> list[Evidence]:
    for number, item in enumerate(ledger, start=1):
        item.id = number
    return ledger


_LINK = re.compile(r"https?://[^\s)\]>\"']+")


def _primary_links(sources: list[Candidate]) -> list[str]:
    """Links in what was read that point to primary sources not yet seen."""

    known = {normalize_url(item.url) for item in sources}
    found: list[str] = []
    for item in sources:
        for match in _LINK.findall(item.extracted):
            url = match.rstrip(".,;:")
            if normalize_url(url) not in known and tier_of(url) == "T1":
                known.add(normalize_url(url))
                found.append(url)
    return found


def _chunks(text: str, size: int = 900, *, most: int = _PAGE_CHUNKS) -> list[str]:
    """Paragraph-aligned chunks of about ``size`` characters, at most ``most``."""

    pieces: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n|\[\.\.\.\]", text):
        paragraph = " ".join(paragraph.split())
        # A page with no paragraphs is one enormous one, of which only the
        # beginning would be read: that alone is cut inside, between sentences.
        parts = (
            [paragraph]
            if len(paragraph) <= _PAGE_READ_CHARS
            else re.split(r"(?<=[.!?\u0964])\s+|(?<=[\u3002\uff01\uff1f])", paragraph)
        )
        for part in parts:
            if not part:
                continue
            if len(current) + len(part) > size and current:
                pieces.append(current)
                current = ""
            current = f"{current} {part}".strip()
    if current:
        pieces.append(current)
    return pieces[:most]


class _BM25:
    """Okapi BM25 over the chunks of one run: the lexical half of retrieval,
    with the cross-encoder as the other."""

    def __init__(self, documents: list[str], k1: float = 1.4, b: float = 0.75) -> None:
        self._docs = [Counter(words_of(doc, 2)) for doc in documents]
        self._lengths = [sum(doc.values()) for doc in self._docs]
        self._average = (sum(self._lengths) / len(self._lengths)) if self._docs else 0.0
        frequency: Counter[str] = Counter()
        for doc in self._docs:
            frequency.update(doc.keys())
        total = len(self._docs)
        self._idf = {
            term: math.log(1 + (total - count + 0.5) / (count + 0.5))
            for term, count in frequency.items()
        }
        self._k1, self._b = k1, b

    def top(self, query: str, limit: int) -> list[int]:
        terms = set(words_of(query, 2))
        scores: list[tuple[float, int]] = []
        for index, doc in enumerate(self._docs):
            score = 0.0
            for term in terms:
                count = doc.get(term, 0)
                if not count:
                    continue
                norm = count + self._k1 * (
                    1 - self._b + self._b * self._lengths[index] / (self._average or 1)
                )
                score += self._idf.get(term, 0.0) * count * (self._k1 + 1) / norm
            if score > 0:
                scores.append((score, index))
        scores.sort(reverse=True)
        return [index for _, index in scores[:limit]]


__all__ = ["Engine", "EngineResult", "Hooks"]
