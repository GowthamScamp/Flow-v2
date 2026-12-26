"""The research pipeline: a question in, a cited answer out, on the clock.

    question
      -> S0/D0 route (one small model call): chat, a follow-up the evidence
         already collected answers, or research
      -> research: the staged engine (research/engine.py). Standard does
         moderate research and Deep goes deep; each stage ends when its work
         is done, within a ceiling of 240 or 600 seconds (ADR-058)
      -> the answer in the chat, or a report in the report panel with a
         summary in the chat, by the output format the user chose

There are no pauses: no clarifying questions and no plan to approve -- the
clock starts at the question. Messages typed during a run steer it; Stop ends
it at once. The pipeline yields the same events as ``AgentLoop.run_turn``
plus ``ResearchEvent`` updates, so the WebSocket drives it the same way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal
from urllib.parse import urlsplit

from ..agent.budget import Budget
from ..agent.cancel import CancelToken, until_cancelled
from ..agent.content import ContentPart
from ..agent.events import (
    AgentEvent,
    ChatMessage,
    ErrorEvent,
    ResearchEvent,
    StateEvent,
    TextDeltaEvent,
    TurnEndEvent,
)
from ..agent.loop import AgentLoop
from ..agent.tokens import TokenCounter
from ..attachments import REFERENCE_PREFIX, display_text, references_in
from ..llm.base import CompletionRequest, LLMClient, ThinkingControl
from ..llm.controls import ReasoningOptions
from ..llm.errors import ProviderError
from ..llm.ollama_client import OllamaClient
from ..tools.base import ApprovalRequest, ToolContext
from ..tools.registry import ToolRegistry
from ..tools.research.notes import Note, NotesStore, Source, SourceMeta
from ..usage import CallModel, CallPurpose, ModelCallRecord
from . import prompts
from .clock import RunClock, RunStopped, bounded, run_stage
from .earlier import (
    EARLIER_CHARS,
    EARLIER_LOCAL_CHARS,
    Earlier,
    earlier,
    files_meant,
    said,
)
from .engine import Engine, EngineResult, Role
from .evidence import Evidence
from .gate import Candidate, Reranker, tier_of
from .presets import Preset
from .quality import relevance_score
from .router import keywords
from .verify import Verdict
from .writer import OUTPUT_FORMATS, REPORT_FORMATS, OutputFormat

_log = logging.getLogger(__name__)

RecordCall = Callable[[ModelCallRecord], Awaitable[None]]
WorkerTools = Callable[[ToolContext], ToolRegistry]
SaveState = Callable[[str, dict[str, Any]], Awaitable[None]]
#: ``(words, since)`` to ``(url, title, passage, published)`` rows.
LibraryLookup = Callable[
    [list[str], float], Awaitable[list[tuple[str, str, str, str | None]]]
]

#: Links in a question are sources the user wants read.
_URL = re.compile(r"https?://[^\s<>()\[\]\"']+", re.IGNORECASE)
#: Sources the user may name for one run.
MAX_USER_SOURCES = 10
_NEXT_STEPS = re.compile(
    r"^#{1,6}\s*(gaps and next steps|next steps|open questions|what would change"
    r" the verdict)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_VERDICTS: dict[str, Verdict] = {
    "supported": "supported",
    "partial": "partial",
    "unsupported": "unsupported",
}
#: The old style names a saved preference or an older client may still send.
_FORMAT_ALIASES = {"brief": "chat"}
#: The answer's text reaches the chat in pieces of this size.
_STREAM_PIECE = 240
#: How much of a file or page the user supplied is searched for the answer: a
#: book. Its best sentences are chosen from all of it, not from its first pages.
_USER_TEXT_CHARS = 500_000


@dataclass
class RunState:
    """What a run needs to start again after the app closed mid-run."""

    question: str = ""
    #: The question with what it leaned on written out, when it leaned on the chat
    #: above: a resumed run may stand below other turns.
    in_full: str = ""
    preset: str = "standard"
    #: The output format (writer.OUTPUT_FORMATS).
    style: str = "chat"
    steering: list[str] = field(default_factory=list)
    #: Pages and files the user supplied: links, and attachment ids.
    user_urls: list[str] = field(default_factory=list)
    user_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunState:
        known = {
            key: value for key, value in data.items() if key in cls.__dataclass_fields__
        }
        state = cls(**known)
        state.style = output_format(state.style)
        return state


@dataclass
class ReportSource:
    number: int
    url: str
    title: str | None
    local_id: int


@dataclass
class ResearchReport:
    markdown: str
    sources: list[ReportSource]
    verification: dict[str, Any]
    grounded: bool
    limited_sources: bool
    basis: str
    stopped_by_budget: str | None = None
    #: Questions worth researching next.
    follow_ups: list[str] = field(default_factory=list)
    style: str = "chat"
    #: The site and date rules the run kept to, in a sentence ("" for none).
    source_rules: str = ""
    #: What it answers, as it was researched.
    question: str = ""


@dataclass
class UserFile:
    """A file the user attached to the question, as text to research."""

    id: str
    name: str
    text: str
    kind: str


#: The text of the attachments with these ids (the ws layer reads them).
UserFileLoader = Callable[[list[str]], Awaitable[list[UserFile]]]


@dataclass
class PipelineConfig:
    preset: Preset
    #: No configured web search provider: key-free sources only.
    limited_sources: bool
    #: Any web search at all (including the built-in fallback).
    web_search_available: bool
    #: How many model requests may run at once: 1 on a local model.
    worker_concurrency: int = 4
    context_window: int = 48_000
    style: str = "chat"
    #: Links the user gave with the question, to read first.
    source_urls: tuple[str, ...] = ()
    #: The user's standing, project and conversation instructions.
    instructions: str = ""
    #: The worker runs on a local model (timing defaults, batching).
    local_model: bool = False
    #: The chat box's web search choice (ADR-057): off reads no web at all,
    #: ask shows each round of searches first, auto runs them.
    web_search: Literal["off", "ask", "auto"] = "auto"


def output_format(value: str | None) -> OutputFormat:
    """A known output format; the old "brief" is the chat answer."""

    name = _FORMAT_ALIASES.get(value or "", value or "")
    return next((item for item in OUTPUT_FORMATS if item == name), "chat")


def user_urls(question: str, given: Iterable[str] = ()) -> list[str]:
    """The links in a question plus any given, deduplicated, at most
    ``MAX_USER_SOURCES``."""

    found = [*given, *(match.rstrip(".,;:!?") for match in _URL.findall(question))]
    clean = [url.strip() for url in found if url.strip().lower().startswith("http")]
    return list(dict.fromkeys(clean))[:MAX_USER_SOURCES]


def follow_ups_from(markdown: str, fallback: Iterable[str] = ()) -> list[str]:
    """At most three things to research next: the bullets under the report's
    next-steps heading, cleaned of citations and markup; else ``fallback``."""

    found: list[str] = []
    match = _NEXT_STEPS.search(markdown)
    if match is not None:
        for line in markdown[match.end() :].splitlines():
            if line.lstrip().startswith("#"):
                break
            bullet = _BULLET.match(line)
            if bullet is None:
                continue
            text = re.sub(r"[*_`]+", "", bullet.group(1))
            text = re.sub(r"\s*\[\d{1,3}\]|\s*\(unverified\)", "", text)
            text = re.sub(r"\s+([?!.,;:])", r"\1", " ".join(text.split()))
            text = text.strip(" .;:")
            if len(text) >= 12:
                found.append(text[:200])
    if not found:
        found = [" ".join(item.split())[:200] for item in fallback if item.strip()]
    return list(dict.fromkeys(found))[:3]


#: Why a file gave no text to research, by attachment kind.
_NO_TEXT = {
    "image": "an image: research reads text only",
    "pdf": "a PDF with no extractable text (it may be scanned)",
}


def _why_unread(error: str) -> str:
    """Why a page the user named was not read, for them: Flow's own reason, or
    only that it did not load when all there is is a network error's text."""

    reason = error.removeprefix("could not fetch page: ")
    if reason != error and not reason.startswith(
        ("page returned HTTP", "this site's robots.txt")
    ):
        return "the page did not load"
    return reason.strip().rstrip(".")[:200]


async def _prefill(client: OllamaClient, request: CompletionRequest) -> None:
    """A warm-up is an optimisation: when it fails the stage reads the
    prompt itself, as it would have anyway."""

    try:
        await client.prefill(request)
    except (ProviderError, OSError):
        _log.debug("Warming a research prompt failed", exc_info=True)


class _StageFailed(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class ResearchPipeline:
    def __init__(
        self,
        *,
        orchestrator: LLMClient,
        worker: LLMClient,
        orchestrator_model: CallModel,
        worker_model: CallModel,
        record_call: RecordCall | None,
        conversation: AgentLoop,
        notes: NotesStore,
        worker_tools: WorkerTools,
        config: PipelineConfig,
        save_state: SaveState | None = None,
        load_files: UserFileLoader | None = None,
        library: LibraryLookup | None = None,
        reranker: Reranker | None = None,
    ) -> None:
        self._orchestrator = orchestrator
        self._worker = worker
        self._orchestrator_model = orchestrator_model
        self._worker_model = worker_model
        self._record_call = record_call
        self._conversation = conversation
        self._notes = notes
        self._worker_tools = worker_tools
        self._config = config
        self._save_state = save_state
        self._load_files = load_files
        self._library = library
        self._reranker = reranker
        self._queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        self._cancel = CancelToken()
        #: The run in progress, for Write now.
        self._active_engine: Engine | None = None
        self._cost = 0.0
        self._state = RunState()
        self._user_sources: list[dict[str, Any]] = []
        #: Why a page could not be read, by its address.
        self._why_unread: dict[str, str] = {}
        #: The run is saved for Resume; a later direction is saved with it.
        self._state_saved = False
        self._saving: asyncio.Task[None] | None = None
        #: What a plain reply has said so far, kept if it is stopped.
        self._reply: list[str] = []
        #: Prompt-cache warm-ups in flight (kept so they are not collected).
        self._warming: set[asyncio.Task[None]] = set()
        self.last_report: ResearchReport | None = None

    # -- public controls ---------------------------------------------------------

    @property
    def preset(self) -> Preset:
        return self._config.preset

    @property
    def config(self) -> PipelineConfig:
        return self._config

    def configure(self, config: PipelineConfig) -> None:
        """Per-run settings: the mode and output format the user chose."""

        self._config = config

    @property
    def worker_concurrency(self) -> int:
        return self._config.worker_concurrency

    @property
    def awaiting_plan(self) -> bool:
        """Plans are no longer reviewed: the clock starts at the question."""

        return False

    def confirm_plan(
        self,
        brief: str | None,
        sub_questions: list[str] | None,
        source_urls: list[str] | None = None,
    ) -> bool:
        del brief, sub_questions, source_urls
        return False

    def write_now(self) -> bool:
        """The user chose Write now: the run writes from what it has found."""

        engine = self._active_engine
        if engine is None or not engine.write_now():
            return False
        self._emit(ResearchEvent("write_now", {}))
        return True

    def steer(self, text: str) -> bool:
        """Mid-run direction ("focus more on X"), used by the stages after it.

        False once the answer is being written: nothing reads it any more, and
        the window then keeps the message for the next turn instead.
        """

        engine = self._active_engine
        cleaned = " ".join(text.split())[:1_000]
        if not cleaned or engine is None or engine.writing or self._cancel.cancelled:
            return False
        self._state.steering.append(cleaned)
        self._emit(ResearchEvent("steer", {"text": cleaned}))
        if self._state_saved:
            # Saved once, before the search: a run resumed from that would not
            # know what the user said since.
            self._saving = asyncio.create_task(
                self._save_direction(self._saving), name="research-save-direction"
            )
        return True

    async def _save_run(self) -> None:
        if self._save_state is not None:
            await self._save_state("research", self._state.to_dict())

    async def _save_direction(self, earlier: asyncio.Task[None] | None) -> None:
        """Save the run again with the user's directions, one after the other."""

        if earlier is not None:
            await asyncio.gather(earlier, return_exceptions=True)
        try:
            await self._save_run()
        except Exception:
            _log.warning("Saving a research direction failed", exc_info=True)

    async def _directions_saved(self) -> None:
        """Wait for them, so that no save comes after the delivered run's."""

        if self._saving is not None:
            await asyncio.gather(self._saving, return_exceptions=True)

    # -- driving ------------------------------------------------------------------

    async def run_turn(
        self,
        message: str | list[ContentPart],
        *,
        cancel: CancelToken | None = None,
        resume: dict[str, Any] | None = None,
        resume_notes: list[Note] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        self._queue = asyncio.Queue()
        self._cancel = cancel or CancelToken()
        self._cost = 0.0
        self._user_sources = []
        self._active_engine = None
        self._state_saved = False
        self._saving = None
        self._reply = []
        self.last_report = None
        task = asyncio.create_task(
            self._drive(message, resume, resume_notes), name="research-pipeline"
        )
        try:
            while True:
                event = await self._queue.get()
                if event is None:
                    break
                yield event
            await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    def _emit(self, event: AgentEvent) -> None:
        self._queue.put_nowait(event)

    async def _drive(
        self,
        message: str | list[ContentPart],
        resume: dict[str, Any] | None,
        resume_notes: list[Note] | None,
    ) -> None:
        try:
            if isinstance(message, str):
                text, files = message, []
            else:
                text, files = display_text(message) or "", references_in(message)
            if resume is None or resume.get("asked_again"):
                self._conversation.history.append(
                    ChatMessage(role="user", content=message)
                )
            self._emit(StateEvent("calling_model"))
            if resume is not None:
                # A run cut off by closing the app starts again, with what it
                # had found kept as evidence.
                state = RunState.from_dict(resume.get("state") or {})
                self._notes.carry_forward(resume_notes or [])
                self._emit(
                    ResearchEvent(
                        "resumed",
                        {
                            "stage": str(resume.get("stage") or ""),
                            "question": state.question,
                        },
                    )
                )
                result = await self._until_stopped(
                    self._run(state.question, state.user_files, resumed=state)
                )
            else:
                result = await self._until_stopped(self._run(text.strip(), files))
            if result is not None:
                await self._directions_saved()
                await self._deliver(result)
            self._emit(StateEvent("done"))
            self._emit(TurnEndEvent(stopped=False))
        except RunStopped:
            self._record_incomplete("run_cancelled")
            self._emit(StateEvent("stopped"))
            self._emit(TurnEndEvent(stopped=True))
        except _StageFailed as exc:
            self._record_incomplete(exc.code)
            self._emit(ErrorEvent(message=exc.message, code=exc.code))
            self._emit(TurnEndEvent(stopped=False))
        finally:
            for warming in tuple(self._warming):
                warming.cancel()
            await self._directions_saved()
            self._queue.put_nowait(None)

    async def _until_stopped(
        self, run: Coroutine[Any, Any, EngineResult | None]
    ) -> EngineResult | None:
        """The run's result; Stop ends it wherever it waits -- a search, a page,
        a model -- and closes what it had open."""

        ended = False

        async def whole() -> EngineResult | None:
            nonlocal ended
            result = await run
            ended = True
            return result

        result = await until_cancelled(whole(), self._cancel)
        if not ended:
            raise RunStopped
        return result

    def _check_cancel(self) -> None:
        if self._cancel.cancelled:
            raise RunStopped

    def _record_incomplete(self, code: str) -> None:
        written = self._active_engine.so_far() if self._active_engine else ""
        if reply := "".join(self._reply).strip():
            # A plain answer to a plain message: no research was stopped.
            summary = reply
        elif written:
            # The reader watched this being written; a reload must not lose it.
            summary = (
                f"{written}\n\n*Research stopped here, before the answer was finished.*"
            )
        else:
            notes = len(self._notes.run_notes())
            summary = (
                "Research stopped before the answer was written. "
                f"{notes} evidence note{' was' if notes == 1 else 's were'} "
                "collected and kept with this task; ask again to continue from "
                f"{'it' if notes == 1 else 'them'}."
            )
        self._conversation.history.append(
            ChatMessage(
                role="assistant", content=summary, incomplete=True, error_code=code
            )
        )

    async def _record(self, record: ModelCallRecord) -> None:
        if record.cost_usd:
            with contextlib.suppress(ValueError):
                self._cost += float(record.cost_usd)
        if self._record_call is not None:
            await self._record_call(record)

    # -- model calls ---------------------------------------------------------------

    async def _ask(
        self,
        system: str,
        prompt: str,
        *,
        role: Role = "reasoner",
        max_tokens: int | None = None,
        history: list[ChatMessage] | None = None,
        on_text: Callable[[str], None] | None = None,
        purpose: CallPurpose = "conversation",
    ) -> str:
        """One model call with no tools, accounted like any other."""

        self._check_cancel()
        worker = role == "worker"
        client = self._worker if worker else self._orchestrator
        # The reasoner thinks as the conversation's Think switch says.
        reasoning = None if worker else self._conversation.reasoning
        if max_tokens is not None:
            reasoning, room = self._thinking(client, reasoning)
            if room:
                asked = [
                    ChatMessage(role="system", content=system),
                    *(history or []),
                    ChatMessage(role="user", content=prompt),
                ]
                # Never so much that the prompt itself no longer fits: past 80%
                # of the window the loop would start to cut it.
                free = int(self._config.context_window * 0.8) - max_tokens - 1
                free -= TokenCounter().estimate(CompletionRequest(messages=asked))
                max_tokens += max(0, min(room, free))
        loop = AgentLoop(
            client,
            ToolRegistry(),
            system,
            max_tokens=max_tokens,
            budget=Budget(max_turns=2, max_tokens=self._config.context_window),
            initial_history=history,
            call_purpose="worker" if worker else purpose,
        )
        loop.configure_accounting(
            self._worker_model if worker else self._orchestrator_model,
            None,
            self._record,
        )
        loop.set_reasoning(reasoning)
        parts: list[str] = []
        failure: ErrorEvent | None = None
        async for event in loop.run_turn(prompt, cancel=self._cancel):
            if event.type == "text_delta":
                parts.append(event.delta)
                if on_text is not None:
                    on_text(event.delta)
            elif event.type == "retry":
                self._emit(event)
            elif event.type == "error":
                failure = event
        self._check_cancel()
        if failure is not None:
            raise _StageFailed(failure.code, failure.message)
        return "".join(parts).strip()

    @staticmethod
    def _thinking(
        client: LLMClient, chosen: ReasoningOptions | None
    ) -> tuple[ReasoningOptions | None, int]:
        """How a stage's call thinks, and the output tokens to add for it: a
        stage's own limit is for its answer, and a model that thinks first
        spent all of it before it wrote a word."""

        if isinstance(client, ThinkingControl):
            return client.bounded_thinking(chosen)
        return chosen, 0

    # -- the engine's hooks ----------------------------------------------------------

    async def ask(
        self,
        system: str,
        prompt: str,
        *,
        role: Role,
        max_tokens: int,
        on_text: Callable[[str], None] | None = None,
    ) -> str:
        return await self._ask(
            system, prompt, role=role, max_tokens=max_tokens, on_text=on_text
        )

    def update(self, kind: str, data: dict[str, Any]) -> None:
        self._emit(ResearchEvent(kind, data))

    def warm(self, system: str, role: Role) -> None:
        """Read a stage's fixed instructions into a local model's prompt cache
        while the run waits on the network, as ADR-036 does for a conversation:
        the stage's request then starts from the cache (time to first token)."""

        client = self._worker if role == "worker" else self._orchestrator
        if not isinstance(client, OllamaClient):
            return
        request = CompletionRequest(
            messages=[
                ChatMessage(role="system", content=system),
                ChatMessage(role="user", content="."),
            ],
            max_tokens=1,
            # As the stage will ask: how it thinks can be part of the prompt.
            reasoning=self._thinking(
                client, None if role == "worker" else self._conversation.reasoning
            )[0],
        )
        task = asyncio.create_task(_prefill(client, request), name="research-warm")
        self._warming.add(task)
        task.add_done_callback(self._warming.discard)

    def write(self, text: str) -> None:
        for start in range(0, len(text), _STREAM_PIECE):
            self._emit(TextDeltaEvent(text[start : start + _STREAM_PIECE]))

    def spent_usd(self) -> float:
        return self._cost

    async def judge(self, batch: list[tuple[int, str, list[str]]]) -> dict[int, str]:
        return {key: str(value) for key, value in (await self._judge(batch)).items()}

    async def read_page(self, url: str, timeout_s: float) -> str | None:
        """Read one page through fetch_page: address checks, robots rules,
        pacing and the user's permissions hold as for any other read."""

        registry = self._worker_tools(
            self._question_context(self._state.in_full or self._state.question)
        )
        result = await bounded(
            registry.dispatch("fetch_page", json.dumps({"url": url})), timeout_s
        )
        if result is None or not result.ok:
            self._why_unread[url] = (
                "it did not load in time"
                if result is None
                else _why_unread(result.error or "")
            )
            return None
        source = self._notes.source_for(url)
        return source.content if source is not None else None

    async def library(
        self, words: list[str], since: float
    ) -> list[tuple[str, str, str, str | None]]:
        if self._library is None:
            return []
        return await self._library(words, since)

    async def persist(self, source: Source, note: Note | None) -> None:
        context = self._conversation.tool_context
        if note is None:
            if context.persist_source is not None:
                await context.persist_source(source, "text/plain")
        elif context.persist_note is not None:
            await context.persist_note(note)

    # -- the run ---------------------------------------------------------------------

    def _guidance(self) -> str:
        parts: list[str] = []
        if self._config.instructions:
            parts.append(
                "The user's standing instructions (follow them where they apply):\n"
                + self._config.instructions[:6_000]
            )
        if self._state.steering:
            parts.append(
                "The user's direction for this run: " + " | ".join(self._state.steering)
            )
        return ("\n\n" + "\n\n".join(parts)) if parts else ""

    def _engine(
        self, question: str, clock: RunClock, above: Earlier | None = None
    ) -> Engine:
        return Engine(
            hooks=self,
            preset=self._config.preset,
            output=output_format(self._config.style),
            question=question,
            notes=self._notes,
            search=self._conversation.tool_context.search_provider,
            reranker=self._reranker,
            slots=self._config.worker_concurrency,
            local_model=self._config.local_model,
            cancel=self._cancel,
            guidance=self._guidance,
            clock=clock,
            network=self._network_allowed(),
            web_off=self._config.web_search == "off",
            approve_round=(
                self._approve_round if self._config.web_search == "ask" else None
            ),
            earlier=above,
            chat_apart=self._worker is not self._orchestrator,
        )

    def _network_allowed(self) -> bool:
        """The engine searches without tools, so a "deny" for network tools
        in the user's permissions has to hold here as well, and so does web
        search set to Off in the chat box."""

        if self._config.web_search == "off":
            return False
        policy = self._conversation.tool_context.permission_policy or {}
        return policy.get("external_apis") != "deny"

    async def _approve_round(self, label: str, queries: list[str]) -> bool:
        """Web search set to Ask (ADR-057): one question per round of searches,
        listing them, rather than one per query -- a Deep run makes dozens."""

        listing = "\n".join(f"- {query}" for query in queries)
        decision = await self._conversation.tool_context.approve(
            ApprovalRequest(
                kind="external_apis",
                summary=f"{label} ({len(queries) or 1} searches)",
                detail=(
                    f"{listing or '- the question itself'}\n\n"
                    "The pages these searches find may be read too. Decline to "
                    "answer from your files and what is already known."
                ),
            )
        )
        return decision.approved

    async def _run(
        self, text: str, files: list[str], *, resumed: RunState | None = None
    ) -> EngineResult | None:
        """What the run found, to deliver; None when it was only a chat reply."""

        question = text
        prior = [note for note in self._notes.all() if note.excerpt]
        preset = self._config.preset
        clock = RunClock(preset.budget_s, preset.hard_stop_s)
        above = None
        if resumed is not None:
            question = resumed.in_full or question
        else:
            before = self._conversation.history[:-1]
            # Which of the two models is a local one is known of the small stages' only.
            short = self._config.local_model or self._worker is not self._orchestrator
            above = earlier(before, EARLIER_LOCAL_CHARS if short else EARLIER_CHARS)
            files = files or [
                file
                for file in files_meant(question, before)
                # One that research has read is evidence already.
                if self._notes.source_for(REFERENCE_PREFIX + file) is None
            ]
        self._state = resumed or self._new_state(question, files)
        self._emit(
            ResearchEvent(
                "run",
                {
                    "mode": preset.name,
                    "budget_s": preset.budget_s,
                    "format": output_format(self._state.style),
                    "question": text[:500],
                },
            )
        )
        engine = self._engine(question, clock, above)
        self._active_engine = engine
        try:
            return await self._research(
                engine, clock, text, files, prior, again=resumed is not None
            )
        finally:
            await engine.close()

    async def _research(
        self,
        engine: Engine,
        clock: RunClock,
        text: str,
        files: list[str],
        prior: list[Note],
        *,
        again: bool,
    ) -> EngineResult | None:
        route = await engine.route()
        question = engine.question
        if question != text and not again:
            self._state.in_full = question
        supplied = bool(files or self._state.user_urls)
        if route.mode == "chat" and not supplied and not again:
            engine.writing = True
            await self._answer(text)
            return None
        if route.mode == "evidence" and prior and not supplied:
            relevant = self._relevant(question, prior)
            if relevant:
                self._notes.carry_forward(relevant)
                return await engine.answer_from(route, self._ledger(relevant))
        if self._save_state is not None:
            # As the one a direction typed meanwhile waits for: saved before this
            # one is through, it would be overwritten by the run without it.
            self._saving = asyncio.create_task(
                self._save_run(), name="research-save-run"
            )
            self._state_saved = True
            await self._saving
        candidates, unread = await self._user_candidates(clock)
        engine.add_sources(candidates, unread)
        if self._config.preset.name == "deep":
            return await engine.deep(route)
        return await engine.standard(route)

    def _new_state(self, question: str, files: list[str]) -> RunState:
        config = self._config
        return RunState(
            question=question,
            preset=config.preset.name,
            style=output_format(config.style),
            user_urls=user_urls(question, config.source_urls),
            user_files=files[:MAX_USER_SOURCES],
        )

    def _ledger(self, notes: list[Note]) -> list[tuple[Evidence, Candidate]]:
        """Earlier evidence in this task, as the engine's ledger."""

        pairs: list[tuple[Evidence, Candidate]] = []
        for index, note in enumerate(notes, start=1):
            source = self._notes.source_for(note.source)
            if source is None or not note.excerpt:
                continue
            candidate = Candidate(
                url=source.url,
                title=source.title or source.url,
                text=source.content[:6_000],
                published=source.meta.published_at,
                origin="library",
                tier=tier_of(source.url),
            )
            pairs.append(
                (
                    Evidence(
                        id=index,
                        source_index=index,
                        url=source.url,
                        title=candidate.title,
                        claim=note.text,
                        quote=note.excerpt,
                        tier=candidate.tier,
                        date=source.meta.published_at,
                    ),
                    candidate,
                )
            )
        return pairs

    def _relevant(
        self, question: str, notes: list[Note], limit: int = 30
    ) -> list[Note]:
        # Scored on the question's keywords: "the" alone matched any note.
        focus = " ".join(keywords(question)) or question
        scored = sorted(
            notes,
            key=lambda note: relevance_score(focus, f"{note.text} {note.excerpt}"),
            reverse=True,
        )
        return [
            note
            for note in scored[:limit]
            if relevance_score(focus, f"{note.text} {note.excerpt}") > 0.15
        ]

    async def _answer(self, text: str) -> None:
        history = said(self._conversation.history[:-1])[-12:]
        while history and history[0].role != "user":
            del history[0]

        def show(delta: str) -> None:
            self._reply.append(delta)
            self._emit(TextDeltaEvent(delta))

        answer = await self._ask(
            prompts.ANSWER_SYSTEM + self._guidance(),
            text,
            history=history,
            on_text=show,
        )
        self._conversation.history.append(ChatMessage(role="assistant", content=answer))

    # -- the user's own sources ------------------------------------------------------

    async def _user_candidates(
        self, clock: RunClock
    ) -> tuple[list[Candidate], list[str]]:
        """The files attached to the question and the pages named in it, read
        before the search; they count as sources like any found page. Also
        returns the ones that could not be read, as "name (why)"."""

        candidates: list[Candidate] = []
        statuses: list[dict[str, Any]] = []
        if self._state.user_files and self._load_files is not None:
            loaded = {
                item.id: item for item in await self._load_files(self._state.user_files)
            }
            for attachment_id in self._state.user_files:
                item = loaded.get(attachment_id)
                reference = REFERENCE_PREFIX + attachment_id
                if item is None or not item.text.strip():
                    statuses.append(
                        {
                            "kind": "file",
                            "source": reference,
                            "name": item.name if item else "Attached file",
                            "status": "skipped" if item else "failed",
                            "detail": _NO_TEXT.get(item.kind, "it has no text")
                            if item
                            else "it is no longer available",
                        }
                    )
                    continue
                source = self._notes.register_source(
                    reference, item.text, title=item.name, meta=SourceMeta(kind="file")
                )
                await self.persist(source, None)
                candidates.append(
                    Candidate(
                        url=reference,
                        title=item.name,
                        text=item.text[:_USER_TEXT_CHARS],
                        origin="user",
                        tier="T1",
                    )
                )
                statuses.append(
                    {
                        "kind": "file",
                        "source": reference,
                        "name": item.name,
                        "status": "read",
                        "chars": len(item.text),
                    }
                )
        pages = await self._read_links(self._state.user_urls, clock)
        for url in self._state.user_urls:
            text = pages.get(url)
            page = self._notes.source_for(url)
            if text and page is not None:
                candidates.append(
                    Candidate(
                        url=page.url,
                        title=page.title or url,
                        text=text[:_USER_TEXT_CHARS],
                        published=page.meta.published_at,
                        origin="user",
                        tier=tier_of(page.url),
                    )
                )
                statuses.append(
                    {
                        "kind": "link",
                        "source": page.url,
                        "name": page.title or url,
                        "status": "read",
                        "chars": len(text),
                    }
                )
            else:
                statuses.append(
                    {
                        "kind": "link",
                        "source": url,
                        "name": url,
                        "status": "failed",
                        "detail": self._why_unread.get(url) or "the page did not load",
                    }
                )
        if statuses:
            self._user_sources = statuses
            self._emit(ResearchEvent("user_sources", {"sources": statuses}))
        unread = [
            f"{item['name']} ({item['detail']})"
            for item in statuses
            if item["status"] != "read"
        ]
        return candidates, unread

    async def _read_links(
        self, urls: list[str], clock: RunClock
    ) -> dict[str, str | None]:
        """The pages the user named, read together: one after the other, a few
        slow ones left the search no time. Stop ends the reading at once."""

        pages: dict[str, str | None] = {}
        if not urls:
            return pages
        search_ends = self._config.preset.ends.get("search", 12.0)

        async def read(url: str) -> None:
            # A paper or a report is larger than a page, and takes longer to
            # arrive and to read; the user named it, so it is worth the wait.
            longest = 15.0 if "pdf" in urlsplit(url).path.lower() else 8.0
            pages[url] = await self.read_page(
                url, min(longest, clock.until(search_ends))
            )

        async def read_all() -> dict[str, str | None]:
            await asyncio.gather(*(read(url) for url in urls))
            return pages

        return await run_stage(
            clock, "links", search_ends, read_all, lambda: pages, self._cancel
        )

    def _question_context(self, question: str) -> ToolContext:
        base = self._conversation.tool_context
        policy = dict(base.permission_policy or {})
        # Asking for research is consent to search and read public pages.
        if policy.get("external_apis") == "ask":
            policy["external_apis"] = "allow"
        return replace(
            base,
            permission_policy=policy if base.permission_policy is not None else None,
            question=question,
            plan=None,
            current_tool_call_id=None,
            current_tool_name=None,
            delivered_guidance=set(),
            source_policy=None,
            user_source_urls=frozenset(self._state.user_urls),
            web_budget=None,
        )

    # -- delivering --------------------------------------------------------------------

    async def _deliver(self, result: EngineResult) -> None:
        self._conversation.history.append(
            ChatMessage(role="assistant", content=result.chat_markdown)
        )
        style = output_format(self._state.style)
        report_sources = [
            ReportSource(number, url, title, local_id)
            for number, url, title, local_id in result.sources
        ]
        verified = result.verification
        grounded = result.grounded
        follow_ups = result.follow_ups or follow_ups_from(result.report_markdown)
        self.last_report = ResearchReport(
            markdown=result.report_markdown,
            sources=report_sources,
            verification=verified,
            grounded=grounded,
            # Web search off, or a round declined, is a run with limited sources.
            limited_sources=self._config.limited_sources
            or self._config.web_search == "off"
            or result.declined,
            basis=(
                "externally_verified"
                if grounded and not int(verified.get("unsupported") or 0)
                else "mixed"
                if grounded
                else "model_knowledge"
            ),
            stopped_by_budget="cut short" if result.stopped_at_limit else None,
            follow_ups=follow_ups,
            style=style,
            question=self._state.in_full or self._state.question,
        )
        if follow_ups:
            self._emit(ResearchEvent("follow_ups", {"questions": follow_ups}))
        self._emit(
            ResearchEvent(
                "finished",
                {
                    "timings": result.timings,
                    "credits": result.credits,
                    "sources": len(result.sources),
                    "report": style in REPORT_FORMATS
                    or self._config.preset.name == "deep",
                },
            )
        )
        if self._save_state is not None:
            await self._save_state(
                "delivered",
                {**self._state.to_dict(), "record": self._record_of(result, style)},
            )

    def _record_of(self, result: EngineResult, style: str) -> dict[str, Any]:
        """What Settings -> Usage shows of a delivered run. Kept locally, with
        the run, and never sent anywhere."""

        took = max(
            (float(str(item.get("end_s") or 0)) for item in result.timings),
            default=0.0,
        )
        return {
            "mode": self._config.preset.name,
            "format": style,
            "took_s": round(took, 1),
            "budget_s": self._config.preset.budget_s,
            "credits": result.credits,
            "searches": result.searches,
            "extracts": result.extracts,
            "sources": len(result.sources),
            "grounded": result.grounded,
            "deadlines": [
                str(item.get("stage"))
                for item in result.timings
                if item.get("outcome") == "deadline"
            ],
        }

    async def _judge(
        self, batch: list[tuple[int, str, list[str]]]
    ) -> dict[int, Verdict]:
        items = "\n\n".join(
            f"Item {claim_id}\nClaim: {claim}\nExcerpts:\n"
            + "\n".join(f'- "{excerpt[:800]}"' for excerpt in excerpts)
            for claim_id, claim, excerpts in batch
        )
        reply = prompts.parse_json_object(
            await self._ask(
                prompts.JUDGE_SYSTEM, items, max_tokens=600, purpose="evaluation"
            )
        )
        verdicts: dict[int, Verdict] = {}
        for entry in reply.get("verdicts") or []:
            if not isinstance(entry, dict):
                continue
            verdict = _VERDICTS.get(str(entry.get("verdict") or ""))
            if verdict is None:
                continue
            try:
                verdicts[int(str(entry.get("id")))] = verdict
            except (TypeError, ValueError):
                continue
        return verdicts


__all__ = [
    "MAX_USER_SOURCES",
    "LibraryLookup",
    "PipelineConfig",
    "RecordCall",
    "ReportSource",
    "ResearchPipeline",
    "ResearchReport",
    "RunState",
    "UserFile",
    "UserFileLoader",
    "follow_ups_from",
    "output_format",
    "user_urls",
]
