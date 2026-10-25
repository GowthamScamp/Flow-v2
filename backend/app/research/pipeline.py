"""The research pipeline (ADR-030).

    question
      -> route (research / answer from evidence / chat / clarify)
      -> clarify (at most three questions; the reply or "skip" continues)
      -> plan: brief + sub-questions, shown and editable before work starts
      -> workers, one per sub-question, in parallel, read-only tools
      -> reflect: gaps, contradictions, weak sources -> another round, until
         saturated or a budget is spent
      -> synthesize from the evidence notes only, with numbered citations
      -> verify every cited claim against its excerpts
      -> deliver, with a "Limitations and confidence" section enforced in code

The orchestrator (the session's model) plans, reflects, writes and judges;
workers (a cheaper model when configured) search, read and record evidence.
The pipeline yields the same events as ``AgentLoop.run_turn`` plus
``ResearchEvent`` updates, so the WebSocket drives it the same way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Literal

from ..agent.budget import Budget
from ..agent.cancel import CancelToken
from ..agent.content import ContentPart, content_text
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
from ..attachments import REFERENCE_PREFIX, display_text, references_in
from ..llm.base import LLMClient
from ..tools.base import ToolContext
from ..tools.registry import ToolRegistry
from ..tools.research.notes import Note, NotesStore, SourceMeta
from ..tools.research.read_source import best_quotes
from ..usage import CallModel, CallPurpose, ModelCallRecord
from . import prompts
from .presets import Preset, estimate_cost
from .quality import AUTHORITY_LABEL, classify, relevance_score
from .sources import SourcePolicy
from .verify import Verdict, verify_report

_log = logging.getLogger(__name__)

Stage = Literal[
    "route", "clarify", "plan", "research", "reflect", "synthesize", "verify", "deliver"
]
RecordCall = Callable[[ModelCallRecord], Awaitable[None]]
WorkerTools = Callable[[ToolContext], ToolRegistry]
SaveState = Callable[[str, dict[str, Any]], Awaitable[None]]

#: A reply that only declines the clarifying questions. It must be the whole
#: reply: "No preference -- focus on the EU" answers them.
_SKIP = re.compile(
    r"^\s*(skip|no|nope|none|go ahead|just start|start)"
    r"(\s+(please|thanks|thank you))?[\s.!]*$",
    re.IGNORECASE,
)
#: Links in a question are sources the user wants read.
_URL = re.compile(r"https?://[^\s<>()\[\]\"']+", re.IGNORECASE)
#: Sources the user may name for one run.
MAX_USER_SOURCES = 10
#: Headings a report's next steps live under, by style.
_NEXT_STEPS = re.compile(
    r"^#{1,6}\s*(gaps and next steps|next steps|open questions|what would change"
    r" the verdict)\b.*$",
    re.IGNORECASE | re.MULTILINE,
)
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_LIMITATIONS = re.compile(r"^#{1,6}\s*Limitations\b.*$", re.IGNORECASE | re.MULTILINE)
_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
_MAX_EVIDENCE_CHARS = 60_000
_DRAFT_PROGRESS_EVERY = 400
_VERDICTS: dict[str, Verdict] = {
    "supported": "supported",
    "partial": "partial",
    "unsupported": "unsupported",
}


@dataclass
class SubQuestion:
    id: int
    text: str
    status: Literal["pending", "running", "done", "failed", "skipped"] = "pending"
    notes: int = 0
    round: int = 0
    summary: str = ""


@dataclass
class RunState:
    """Everything needed to resume a run, stored at each stage."""

    question: str = ""
    clarifications: str = ""
    brief: str = ""
    sub_questions: list[SubQuestion] = field(default_factory=list)
    round: int = 0
    steering: list[str] = field(default_factory=list)
    contradictions: list[dict[str, Any]] = field(default_factory=list)
    stopped_by_budget: str | None = None
    preset: str = "standard"
    #: The report style (prompts.REPORT_STYLES).
    style: str = "detailed"
    #: The run's site and date rules (SourcePolicy.to_dict()).
    policy: dict[str, Any] = field(default_factory=dict)
    #: Pages and files the user supplied: links, and attachment ids.
    user_urls: list[str] = field(default_factory=list)
    user_files: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RunState:
        state = cls(
            **{
                key: value
                for key, value in data.items()
                if key in cls.__dataclass_fields__ and key != "sub_questions"
            }
        )
        state.sub_questions = [
            SubQuestion(**item)
            for item in data.get("sub_questions") or []
            if isinstance(item, dict)
        ]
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
    #: Questions worth researching next, from the report's next steps.
    follow_ups: list[str] = field(default_factory=list)
    style: str = "detailed"
    #: The site and date rules the run kept to, in a sentence ("" for none).
    source_rules: str = ""


@dataclass
class UserFile:
    """A file the user attached to the question, as text to research."""

    id: str
    name: str
    text: str
    kind: str


#: The text of the attachments with these ids (the ws layer reads them).
UserFileLoader = Callable[[list[str]], Awaitable[list[UserFile]]]


#: Tools whose successful call means a worker has read that source.
_READING_TOOLS = frozenset({"fetch_page", "read_source"})
#: Quotes kept from a page a worker read but did not quote, and per worker.
_KEPT_QUOTES_PER_SOURCE = 2
_KEPT_QUOTES_PER_WORKER = 4


@dataclass
class PipelineConfig:
    preset: Preset
    #: No configured web search provider: key-free sources only.
    limited_sources: bool
    #: Any web search at all (including the built-in fallback).
    web_search_available: bool
    worker_concurrency: int = 3
    context_window: int = 48_000
    style: prompts.ReportStyle = "detailed"
    source_policy: SourcePolicy = field(default_factory=SourcePolicy)
    #: Links the user gave with the question, to read first.
    source_urls: tuple[str, ...] = ()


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
            # Markup first: the check marks a claim "*(unverified)*".
            text = re.sub(r"[*_`]+", "", bullet.group(1))
            text = re.sub(r"\s*\[\d{1,3}\]|\s*\(unverified\)", "", text)
            text = re.sub(r"\s+([?!.,;:])", r"\1", " ".join(text.split()))
            text = text.strip(" .;:")
            if len(text) >= 12:
                found.append(text[:200])
    if not found:
        found = [" ".join(item.split())[:200] for item in fallback if item.strip()]
    return list(dict.fromkeys(found))[:3]


def _file_reference(attachment_id: str) -> str:
    """How a user's file is named as a source: its attachment reference."""

    return REFERENCE_PREFIX + attachment_id


def _authority(url: str, meta: SourceMeta | None) -> str:
    if meta is not None and meta.kind == "file":
        return "your file"
    return AUTHORITY_LABEL[classify(url)]


#: Why a file gave no text to research, by attachment kind.
_NO_TEXT = {
    "image": "an image: research reads text only",
    "pdf": "a PDF with no extractable text (it may be scanned)",
}


class _Stopped(Exception):
    pass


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
        self._queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        self._cancel = CancelToken()
        self._children: set[CancelToken] = set()
        self._cost = 0.0
        self._started = time.monotonic()
        self._state = RunState()
        #: The user's decision on the plan: brief, sub-questions, and the pages
        #: to read first (None keeps the ones found in the question).
        self._plan_decision: (
            asyncio.Future[tuple[str, list[str], list[str] | None]] | None
        ) = None
        self._pending_clarify: str | None = None
        #: Files attached to a question that is waiting for its clarifications.
        self._pending_files: list[str] = []
        #: How each of the user's own sources was read, for the dock.
        self._user_sources: list[dict[str, Any]] = []
        #: The last reflection's gaps: follow-ups when the report names none.
        self._last_gaps: list[str] = []
        #: The user started this run (approved its plan, chose an auto-starting
        #: preset, or resumed it): workers may then search and read public
        #: pages without asking at every call. A "deny" policy still denies.
        self._network_consent = False
        self.last_report: ResearchReport | None = None

    # -- public controls ---------------------------------------------------------

    @property
    def preset(self) -> Preset:
        return self._config.preset

    def configure(self, config: PipelineConfig) -> None:
        """Per-run settings (the preset and budgets the user chose)."""

        self._config = config

    @property
    def worker_concurrency(self) -> int:
        """How many workers run at once, as the session's models allow."""

        return self._config.worker_concurrency

    @property
    def awaiting_plan(self) -> bool:
        return self._plan_decision is not None and not self._plan_decision.done()

    def confirm_plan(
        self,
        brief: str | None,
        sub_questions: list[str] | None,
        source_urls: list[str] | None = None,
    ) -> bool:
        """Start the workers, with the user's edits to the plan and the pages
        they want read first (``None`` keeps the ones in the question)."""

        if not self.awaiting_plan:
            return False
        assert self._plan_decision is not None
        edited = [" ".join(item.split())[:500] for item in sub_questions or []]
        self._plan_decision.set_result(
            (
                brief or self._state.brief,
                [item for item in edited if item],
                None if source_urls is None else list(source_urls),
            )
        )
        return True

    def steer(self, text: str) -> None:
        """Mid-run direction ("focus more on X", "skip Y"), used between stages."""

        cleaned = " ".join(text.split())[:1_000]
        if cleaned:
            self._state.steering.append(cleaned)
            self._emit(ResearchEvent("steer", {"text": cleaned}))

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
        self._children = set()
        self._cost = 0.0
        self._started = time.monotonic()
        self._user_sources = []
        self._last_gaps = []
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
        stop_watch = asyncio.create_task(self._watch_cancel())
        try:
            # The question as typed; attached files are sources, not its text.
            if isinstance(message, str):
                text, files = message, []
            else:
                text, files = display_text(message) or "", references_in(message)
            if resume is None:
                self._conversation.history.append(
                    ChatMessage(role="user", content=message)
                )
            self._emit(StateEvent("calling_model"))
            if resume is not None:
                self._state = RunState.from_dict(resume.get("state") or {})
                self._notes.carry_forward(resume_notes or [])
                await self._resume(str(resume.get("stage") or "research"))
            else:
                await self._run(text.strip(), files)
            self._emit(StateEvent("done"))
            self._emit(TurnEndEvent(stopped=False))
        except _Stopped:
            self._record_incomplete("run_cancelled")
            self._emit(StateEvent("stopped"))
            self._emit(TurnEndEvent(stopped=True))
        except _StageFailed as exc:
            self._record_incomplete(exc.code)
            self._emit(ErrorEvent(message=exc.message, code=exc.code))
            self._emit(TurnEndEvent(stopped=False))
        finally:
            stop_watch.cancel()
            await asyncio.gather(stop_watch, return_exceptions=True)
            self._queue.put_nowait(None)

    async def _watch_cancel(self) -> None:
        await self._cancel.wait()
        for token in list(self._children):
            token.cancel()
        if self._plan_decision is not None and not self._plan_decision.done():
            self._plan_decision.cancel()

    def _check_cancel(self) -> None:
        if self._cancel.cancelled:
            raise _Stopped

    def _record_incomplete(self, code: str) -> None:
        notes = len(self._notes.run_notes())
        summary = (
            f"Research stopped before the report was written. {notes} evidence "
            f"note{'s' if notes != 1 else ''} were collected and are kept with this "
            "conversation; ask again to continue from them."
        )
        self._conversation.history.append(
            ChatMessage(
                role="assistant", content=summary, incomplete=True, error_code=code
            )
        )

    async def _stage(self, stage: Stage, status: str = "started", **data: Any) -> None:
        self._check_cancel()
        self._emit(ResearchEvent("stage", {"stage": stage, "status": status, **data}))
        if (
            status == "started"
            and self._save_state is not None
            and stage
            not in {
                "route",
                "clarify",
            }
        ):
            await self._save_state(stage, self._state.to_dict())

    def _progress(self) -> None:
        preset = self._config.preset
        self._emit(
            ResearchEvent(
                "progress",
                {
                    "sources": len(self._notes.run_sources()),
                    "notes": len(self._notes.run_notes()),
                    "cost_usd": round(self._cost, 4),
                    "elapsed_s": round(time.monotonic() - self._started, 1),
                    "max_sources": preset.max_sources,
                    "max_cost_usd": preset.max_cost_usd,
                    "max_minutes": preset.max_minutes,
                },
            )
        )

    def _budget_spent(self, *, interrupting: bool = False) -> str | None:
        """The budget that is spent, if any.

        ``interrupting`` asks whether a worker already running must stop. The
        source limit never interrupts: fetch_page refuses sources past it, and
        a worker should still record what it has already read.
        """

        preset = self._config.preset
        if not interrupting and len(self._notes.run_sources()) >= preset.max_sources:
            return "source limit"
        if time.monotonic() - self._started >= preset.max_minutes * 60:
            return "time limit"
        if self._cost >= preset.max_cost_usd:
            return "cost limit"
        return None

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
        max_tokens: int | None = None,
        history: list[ChatMessage] | None = None,
        stream_to_user: bool = False,
        on_progress: Callable[[int], None] | None = None,
        purpose: CallPurpose = "conversation",
    ) -> str:
        """One orchestrator call with no tools, accounted like any other."""

        self._check_cancel()
        loop = AgentLoop(
            self._orchestrator,
            ToolRegistry(),
            system,
            max_tokens=max_tokens,
            budget=Budget(max_turns=2, max_tokens=self._config.context_window),
            initial_history=history,
            call_purpose=purpose,
        )
        loop.configure_accounting(self._orchestrator_model, None, self._record)
        parts: list[str] = []
        failure: ErrorEvent | None = None
        written = 0
        async for event in loop.run_turn(prompt, cancel=self._cancel):
            if event.type == "text_delta":
                parts.append(event.delta)
                if stream_to_user:
                    self._emit(event)
                if on_progress is not None:
                    written += len(event.delta)
                    if written >= _DRAFT_PROGRESS_EVERY:
                        on_progress(sum(len(part) for part in parts))
                        written = 0
            elif event.type == "retry":
                self._emit(event)
            elif event.type == "error":
                failure = event
        self._check_cancel()
        if failure is not None:
            raise _StageFailed(failure.code, failure.message)
        return "".join(parts).strip()

    # -- the run ---------------------------------------------------------------------

    async def _run(self, text: str, files: list[str]) -> None:
        prior = [note for note in self._notes.all() if note.excerpt]
        if self._pending_clarify is not None:
            question = self._pending_clarify
            # Files sent with the question count, and any sent with the answers.
            files = list(dict.fromkeys([*self._pending_files, *files]))
            self._pending_clarify, self._pending_files = None, []
            clarifications = "" if _SKIP.match(text) else text
        else:
            question, clarifications = text, ""
            await self._stage("route")
            route = prompts.parse_json_object(
                await self._ask(
                    prompts.ROUTE_SYSTEM, self._route_prompt(text, prior, files)
                )
            )
            mode = str(route.get("mode") or "research")
            # Files and links to read need a run: no answer from memory reads them.
            supplied = bool(files or user_urls(text, self._config.source_urls))
            if mode == "chat" and not supplied:
                await self._answer(text)
                return
            if mode == "evidence" and prior and not supplied:
                relevant = self._relevant(text, prior)
                if relevant:
                    self._notes.carry_forward(relevant)
                    self._state = self._new_state(text, "", [])
                    await self._write_and_deliver()
                    return
                # Nothing collected earlier bears on it: research it after all,
                # rather than answer from model knowledge.
            questions = prompts.string_list(route.get("questions"), 3)
            if mode == "clarify" and questions and self._config.preset.clarify:
                self._pending_files = files
                await self._clarify(text, questions)
                return
        # Earlier, already-verified evidence in this conversation counts.
        self._notes.carry_forward(self._relevant(question, prior))
        self._state = self._new_state(question, clarifications, files)
        self._estimate()
        await self._load_user_files()
        await self._plan()
        await self._fetch_user_urls()
        await self._research()
        await self._write_and_deliver()

    def _new_state(
        self, question: str, clarifications: str, files: list[str]
    ) -> RunState:
        config = self._config
        return RunState(
            question=question,
            clarifications=clarifications,
            preset=config.preset.name,
            style=config.style,
            policy=config.source_policy.to_dict(),
            user_urls=user_urls(f"{question}\n{clarifications}", config.source_urls),
            user_files=files[:MAX_USER_SOURCES],
        )

    @property
    def _policy(self) -> SourcePolicy:
        """The run's site and date rules, as stored with it (so a resumed run
        keeps the rules it started with)."""

        return SourcePolicy.from_dict(self._state.policy)

    async def _resume(self, stage: str) -> None:
        # Asking to resume is consent to continue the run as planned.
        self._network_consent = True
        self._emit(
            ResearchEvent("resumed", {"stage": stage, "question": self._state.question})
        )
        # Sources are citeable only once read in this run: read the user's again.
        await self._load_user_files()
        if stage in {"plan", "route", "clarify"} or not self._state.sub_questions:
            await self._plan()
        if stage in {"plan", "research", "reflect"}:
            for item in self._state.sub_questions:
                if item.status in {"running", "failed"}:
                    item.status = "pending"
            await self._fetch_user_urls()
            await self._research()
        await self._write_and_deliver()

    def _route_prompt(self, text: str, prior: list[Note], files: list[str]) -> str:
        evidence = "\n".join(f"- {note.text}" for note in prior[-25:]) or "(none yet)"
        earlier = [
            content_text(message.content)[:400]
            for message in self._conversation.history[-7:-1]
            if message.role in {"user", "assistant"} and message.content
        ]
        attached = (
            f"\n\nThe user attached {len(files)} file(s) to research." if files else ""
        )
        return (
            f"Latest message:\n{text}{attached}\n\nRecent conversation:\n"
            + ("\n---\n".join(earlier) or "(none)")
            + f"\n\nEvidence already collected:\n{evidence}"
        )

    # -- the user's own sources --------------------------------------------------

    async def _load_user_files(self) -> None:
        """Register the files attached to the question as sources of this run."""

        ids = self._state.user_files
        if not ids or self._load_files is None:
            return
        loaded = {item.id: item for item in await self._load_files(ids)}
        persist = self._conversation.tool_context.persist_source
        statuses: list[dict[str, Any]] = []
        for attachment_id in ids:
            item = loaded.get(attachment_id)
            reference = _file_reference(attachment_id)
            if item is None:
                statuses.append(
                    {
                        "kind": "file",
                        "source": reference,
                        "name": "Attached file",
                        "status": "failed",
                        "detail": "it is no longer available",
                    }
                )
                continue
            if not item.text.strip():
                statuses.append(
                    {
                        "kind": "file",
                        "source": reference,
                        "name": item.name,
                        "status": "skipped",
                        "detail": _NO_TEXT.get(item.kind, "it has no text"),
                    }
                )
                continue
            source = self._notes.register_source(
                reference, item.text, title=item.name, meta=SourceMeta(kind="file")
            )
            if persist is not None:
                await persist(source, "text/plain")
            statuses.append(
                {
                    "kind": "file",
                    "source": source.url,
                    "name": item.name,
                    "status": "read",
                    "chars": len(item.text),
                }
            )
        self._user_sources = [
            *(item for item in self._user_sources if item["kind"] != "file"),
            *statuses,
        ]
        self._emit(ResearchEvent("user_sources", {"sources": self._user_sources}))
        self._progress()

    async def _fetch_user_urls(self) -> None:
        """Read the pages the user named before the workers start: through the
        worker tools, so the address checks, robots rules, pacing and the
        user's permissions hold as for any other fetch."""

        urls = self._state.user_urls
        if not urls:
            return
        registry = self._worker_tools(self._question_context(self._state.question))
        statuses: list[dict[str, Any]] = []
        for url in urls:
            self._check_cancel()
            result = await registry.dispatch("fetch_page", json.dumps({"url": url}))
            source = self._notes.source_for(url)
            if result.ok and source is not None:
                statuses.append(
                    {
                        "kind": "link",
                        "source": source.url,
                        "name": source.title or url,
                        "status": "read",
                        "chars": len(source.content),
                    }
                )
            else:
                statuses.append(
                    {
                        "kind": "link",
                        "source": url,
                        "name": url,
                        "status": "failed",
                        "detail": (result.error or "it could not be read")[:300],
                    }
                )
        self._user_sources = [
            *(item for item in self._user_sources if item["kind"] != "link"),
            *statuses,
        ]
        self._emit(ResearchEvent("user_sources", {"sources": self._user_sources}))
        self._progress()

    def _user_source_lines(self, *, read_only: bool) -> str:
        """The user's sources as prompt lines: those read (with the reference
        to open them by), and before reading, the pages still to be read."""

        lines: list[str] = []
        for item in self._user_sources:
            if item["status"] != "read":
                continue
            kind = "your file" if item["kind"] == "file" else "a page you chose"
            lines.append(f'- {item["name"]} ({kind}): source "{item["source"]}"')
        if not read_only:
            read = {item["source"] for item in self._user_sources}
            lines.extend(
                f"- {url} (a page you chose, read after the plan)"
                for url in self._state.user_urls
                if url not in read
            )
        return "\n".join(lines)

    def _sources_note(self) -> str:
        """For Limitations: the run's source rules, and the user's sources that
        could not be read (" ..." or "")."""

        note = ""
        if rules := self._policy.describe():
            note += f" {rules}"
        unread = [
            f"{item['name']} ({item.get('detail') or 'not read'})"
            for item in self._user_sources
            if item["status"] != "read"
        ]
        if unread:
            note += " Of your own sources, these could not be read: "
            note += "; ".join(unread) + "."
        return note

    def _relevant(
        self, question: str, notes: list[Note], limit: int = 30
    ) -> list[Note]:
        scored = sorted(
            notes,
            key=lambda note: relevance_score(question, f"{note.text} {note.excerpt}"),
            reverse=True,
        )
        return [
            note
            for note in scored[:limit]
            if relevance_score(question, f"{note.text} {note.excerpt}") > 0.15
        ]

    def _estimate(self) -> None:
        def price(model: CallModel) -> tuple[float, float] | None:
            rates = model.prices
            return (float(rates.input), float(rates.output)) if rates else None

        preset = self._config.preset
        self._emit(
            ResearchEvent(
                "estimate",
                {
                    "preset": preset.name,
                    "estimated_cost_usd": estimate_cost(
                        preset,
                        orchestrator_price=price(self._orchestrator_model),
                        worker_price=price(self._worker_model),
                    ),
                    "max_sources": preset.max_sources,
                    "max_minutes": preset.max_minutes,
                    "max_cost_usd": preset.max_cost_usd,
                    "limited_sources": self._config.limited_sources,
                },
            )
        )

    async def _answer(self, text: str) -> None:
        history = [
            message
            for message in self._conversation.history[:-1]
            if message.role in {"user", "assistant"} and not message.tool_calls
        ][-12:]
        answer = await self._ask(
            prompts.ANSWER_SYSTEM, text, history=history, stream_to_user=True
        )
        self._conversation.history.append(ChatMessage(role="assistant", content=answer))

    async def _clarify(self, question: str, questions: list[str]) -> None:
        await self._stage("clarify")
        self._pending_clarify = question
        self._emit(ResearchEvent("clarify", {"questions": questions}))
        reply = (
            "Before I start, a few questions so the research covers what you "
            "need:\n\n"
            + "\n".join(f"{index}. {item}" for index, item in enumerate(questions, 1))
            + "\n\nAnswer them, or reply “skip” to start with reasonable defaults."
        )
        for start in range(0, len(reply), 200):
            self._emit(TextDeltaEvent(reply[start : start + 200]))
        self._conversation.history.append(ChatMessage(role="assistant", content=reply))

    async def _plan(self) -> None:
        state = self._state
        preset = self._config.preset
        await self._stage("plan")
        prompt = f"Question: {state.question}"
        if state.clarifications:
            prompt += f"\nThe user clarified: {state.clarifications}"
        if state.steering:
            prompt += "\nUser steering: " + " | ".join(state.steering)
        if hint := prompts.STYLE_PLAN_HINT.get(state.style, ""):
            prompt += f"\n{hint}"
        if rules := self._policy.instructions():
            prompt += f"\nSource rules for this run: {rules}"
        if supplied := self._user_source_lines(read_only=False):
            prompt += (
                "\nThe user supplied these sources; the research reads them first, "
                f"so plan sub-questions they can help answer:\n{supplied}"
            )
        reply = prompts.parse_json_object(
            await self._ask(
                prompts.PLAN_SYSTEM.replace("{limit}", str(preset.sub_questions)),
                prompt,
            )
        )
        brief = " ".join(str(reply.get("brief") or "").split())[:3_000]
        subs = prompts.string_list(reply.get("sub_questions"), preset.sub_questions)
        state.brief = brief or f"Answer: {state.question}"
        state.sub_questions = [
            SubQuestion(id=index, text=text)
            for index, text in enumerate(subs or [state.question], start=1)
        ]
        if preset.review_plan:
            await self._await_plan_review()
        self._network_consent = True
        self._emit_plan(awaiting=False)
        await self._stage("plan", "done")

    def _emit_plan(self, *, awaiting: bool) -> None:
        self._emit(
            ResearchEvent(
                "plan",
                {
                    "brief": self._state.brief,
                    "sub_questions": [
                        asdict(item) for item in self._state.sub_questions
                    ],
                    "awaiting_confirmation": awaiting,
                    "style": self._state.style,
                    "source_urls": list(self._state.user_urls),
                    # As rules to keep: the plan is reviewed before the run.
                    "source_rules": self._policy.instructions(),
                },
            )
        )

    async def _await_plan_review(self) -> None:
        loop = asyncio.get_running_loop()
        self._plan_decision = loop.create_future()
        self._emit_plan(awaiting=True)
        self._emit(StateEvent("awaiting_approval"))
        if self._save_state is not None:
            await self._save_state("plan", self._state.to_dict())
        try:
            brief, edited, sources = await self._plan_decision
        except asyncio.CancelledError:
            if self._cancel.cancelled:
                raise _Stopped from None
            raise
        finally:
            self._plan_decision = None
        self._check_cancel()
        self._state.brief = " ".join(brief.split())[:3_000] or self._state.brief
        if sources is not None:
            self._state.user_urls = user_urls("", sources)
        if edited:
            self._state.sub_questions = [
                SubQuestion(id=index, text=text)
                for index, text in enumerate(edited[:12], start=1)
            ]
        self._emit(StateEvent("calling_model"))

    async def _research(self) -> None:
        state = self._state
        preset = self._config.preset
        while True:
            pending = [item for item in state.sub_questions if item.status == "pending"]
            if pending:
                await self._stage("research", round=state.round)
                await self._run_workers(pending)
                await self._stage("research", "done", round=state.round)
            spent = self._budget_spent()
            if spent is not None:
                state.stopped_by_budget = spent
                self._emit(ResearchEvent("limit", {"reason": spent}))
                return
            if state.round >= preset.reflect_rounds:
                return
            state.round += 1
            if not await self._reflect():
                return

    async def _run_workers(self, pending: list[SubQuestion]) -> None:
        gate = asyncio.Semaphore(max(1, self._config.worker_concurrency))

        async def guarded(item: SubQuestion) -> None:
            async with gate:
                try:
                    await self._run_worker(item)
                except _Stopped:
                    raise
                except Exception:
                    # One sub-question going wrong is that worker's failure, not
                    # the run's (B-127): before, it escaped gather and took the
                    # whole run down with the other workers still going. With
                    # every worker failed, the run answers without evidence.
                    _log.exception("Research worker failed: %s", item.text[:120])
                    item.status = "failed"
                    self._emit(
                        ResearchEvent(
                            "worker",
                            {
                                **asdict(item),
                                "error": "This sub-question could not be researched.",
                            },
                        )
                    )

        await asyncio.gather(*(guarded(item) for item in pending))
        self._check_cancel()

    async def _run_worker(self, item: SubQuestion) -> None:
        if self._cancel.cancelled:
            return
        spent = self._budget_spent()
        if spent is not None:
            item.status = "skipped"
            self._emit(ResearchEvent("worker", {**asdict(item), "reason": spent}))
            return
        item.status = "running"
        item.round = self._state.round
        self._emit(ResearchEvent("worker", asdict(item)))
        token = CancelToken()
        self._children.add(token)
        # The budget is otherwise checked between steps, so a single stalled
        # model call could hold the run past its time limit indefinitely.
        remaining = self._config.preset.max_minutes * 60 - (
            time.monotonic() - self._started
        )
        deadline = asyncio.get_running_loop().call_later(
            max(0.0, remaining), token.cancel
        )
        registry = self._worker_tools(self._question_context(item.text))
        search_hint = (
            "web_search for the sub-question (one or two focused queries); "
            "search_papers for scholarly topics; search_wikipedia for background."
            if self._config.web_search_available
            else "search_papers for scholarly topics and search_wikipedia for "
            "background (no general web search is configured)."
        )
        loop = AgentLoop(
            self._worker,
            registry,
            prompts.WORKER_SYSTEM.replace("{search_hint}", search_hint),
            budget=Budget(
                max_turns=self._config.preset.worker_turns,
                max_tokens=self._config.context_window,
            ),
            call_purpose="worker",
        )
        loop.configure_accounting(self._worker_model, None, self._record)
        brief = self._state.brief
        guidance = (
            "\nUser steering: " + " | ".join(self._state.steering)
            if self._state.steering
            else ""
        )
        if rules := self._policy.instructions():
            guidance += f"\nSource rules for this run: {rules}"
        if supplied := self._user_source_lines(read_only=True):
            guidance += (
                "\nThe user's own sources, already read: when one bears on your "
                "sub-question, start there -- find the passages with read_source "
                f"and quote them with save_note.\n{supplied}"
            )
        failure: str | None = None
        summary: list[str] = []
        # What this worker read, by call: kept as evidence if it quotes nothing.
        reading: dict[str, str] = {}
        read: list[str] = []
        try:
            async for event in loop.run_turn(
                f"Research brief: {brief}\n\nYour sub-question: {item.text}{guidance}",
                cancel=token,
            ):
                if event.type in {"tool_call", "tool_result", "retry"}:
                    self._emit(event)
                    if event.type == "tool_call" and event.name in _READING_TOOLS:
                        target = event.args.get("url") or event.args.get("source")
                        if isinstance(target, str):
                            reading[event.tool_call_id] = target
                    if event.type == "tool_result":
                        if event.ok and event.tool_call_id in reading:
                            read.append(reading[event.tool_call_id])
                        self._progress()
                        if self._budget_spent(interrupting=True) is not None:
                            token.cancel()
                elif event.type == "text_delta":
                    summary.append(event.delta)
                elif event.type == "error":
                    failure = event.message
        finally:
            deadline.cancel()
            self._children.discard(token)
        item.notes = sum(
            1 for note in self._notes.run_notes() if note.question == item.text
        )
        kept = 0
        if not item.notes and read:
            kept = await self._keep_read_evidence(item, read)
            item.notes = kept
        item.summary = "".join(summary).strip()[:600]
        item.status = "failed" if failure and not item.notes else "done"
        data = asdict(item)
        if failure:
            data["error"] = failure
        if kept:
            data["kept_quotes"] = kept
        self._emit(ResearchEvent("worker", data))

    async def _keep_read_evidence(self, item: SubQuestion, read: list[str]) -> int:
        """Quote the pages a worker read but did not quote (B-098, ADR-038).

        A small local model often reads the right pages and ends without
        calling save_note, which left the run with no evidence at all and a
        report from model knowledge. The passages of those pages that best
        answer the sub-question are kept instead -- verbatim, through the same
        persistence as save_note -- so the report and its claim check rest on
        text this run actually fetched.
        """

        context = self._question_context(item.text)
        kept = 0
        for target in dict.fromkeys(read):
            source = self._notes.source_for(target)
            if (
                source is None
                or not self._notes.source_fetched_this_run(source)
                or not source.content.strip()
            ):
                continue
            # The worker's allowance, not only the page's (B-108): checked only
            # between pages, a page could take it past four.
            allowance = min(_KEPT_QUOTES_PER_SOURCE, _KEPT_QUOTES_PER_WORKER - kept)
            for quote in best_quotes(source.content, item.text, count=allowance)[
                :allowance
            ]:
                note = self._notes.add(
                    quote,
                    source.url,
                    excerpt=quote,
                    locator=source.title,
                    question=item.text,
                )
                if context.persist_note is not None:
                    await context.persist_note(note)
                kept += 1
            if kept >= _KEPT_QUOTES_PER_WORKER:
                break
        return kept

    def _question_context(self, question: str) -> ToolContext:
        base = self._conversation.tool_context
        policy = dict(base.permission_policy or {})
        if self._network_consent and policy.get("external_apis") == "ask":
            policy["external_apis"] = "allow"
        rules = self._policy
        return replace(
            base,
            permission_policy=policy if base.permission_policy is not None else None,
            max_sources=self._config.preset.max_sources,
            question=question,
            plan=None,
            current_tool_call_id=None,
            current_tool_name=None,
            delivered_guidance=set(),
            source_policy=rules if rules.active else None,
            user_source_urls=frozenset(self._state.user_urls),
        )

    def _numbered_sources(self, notes: list[Note]) -> list[ReportSource]:
        sources: list[ReportSource] = []
        seen: set[str] = set()
        for note in notes:
            registered = self._notes.source_for(note.source)
            if registered is None or registered.url in seen:
                continue
            seen.add(registered.url)
            sources.append(
                ReportSource(
                    len(sources) + 1, registered.url, registered.title, registered.id
                )
            )
        return sources

    def _evidence_text(self, notes: list[Note], sources: list[ReportSource]) -> str:
        blocks: list[str] = []
        for source in sources:
            registered = self._notes.source_for(source.url)
            meta = registered.meta if registered else None
            about = ", ".join(
                part
                for part in (
                    meta.publisher if meta else None,
                    meta.published_at if meta else None,
                    _authority(source.url, meta),
                )
                if part
            )
            lines = [
                f"[{source.number}] {source.title or source.url} ({about})",
                source.url,
            ]
            for note in notes:
                if note.source == source.url and note.excerpt:
                    where = f" ({note.locator})" if note.locator else ""
                    lines.append(f"  - claim: {note.text}")
                    lines.append(f'    excerpt{where}: "{note.excerpt[:1_200]}"')
            blocks.append("\n".join(lines))
        text = "\n\n".join(blocks)
        return text[:_MAX_EVIDENCE_CHARS]

    async def _reflect(self) -> bool:
        """Another round? True when new sub-questions were added."""

        state = self._state
        await self._stage("reflect", round=state.round)
        notes = self._notes.run_notes()
        sources = self._numbered_sources(notes)
        prompt = (
            f"Question: {state.question}\nBrief: {state.brief}\n"
            "Sub-questions so far:\n"
            + "\n".join(
                f"- {item.text} ({item.notes} notes)" for item in state.sub_questions
            )
            + "\n\nEvidence:\n"
            + (self._evidence_text(notes, sources)[:30_000] or "(none)")
        )
        if state.steering:
            prompt += "\n\nUser steering: " + " | ".join(state.steering)
        reply = prompts.parse_json_object(
            await self._ask(prompts.REFLECT_SYSTEM.replace("{limit}", "3"), prompt)
        )
        gaps = prompts.string_list(reply.get("gaps"), 3)
        self._last_gaps = gaps
        contradictions = [
            item for item in reply.get("contradictions") or [] if isinstance(item, dict)
        ][:5]
        state.contradictions = contradictions
        saturated = bool(reply.get("saturated")) or not gaps
        self._emit(
            ResearchEvent(
                "reflection",
                {
                    "saturated": saturated,
                    "gaps": gaps,
                    "contradictions": contradictions,
                    "weak": prompts.string_list(reply.get("weak"), 5),
                },
            )
        )
        await self._stage("reflect", "done", round=state.round)
        if saturated:
            return False
        known = {item.text.lower() for item in state.sub_questions}
        for gap in gaps:
            if gap.lower() not in known:
                state.sub_questions.append(
                    SubQuestion(
                        id=len(state.sub_questions) + 1, text=gap, round=state.round
                    )
                )
        self._emit_plan(awaiting=False)
        return True

    async def _write_and_deliver(self) -> None:
        state = self._state
        notes = [note for note in self._notes.run_notes() if note.excerpt]
        sources = self._numbered_sources(notes)
        await self._stage("synthesize", notes=len(notes), sources=len(sources))
        if not sources:
            await self._deliver_without_evidence()
            return
        prompt = (
            f"Question: {state.question}\n"
            + (
                f"The user clarified: {state.clarifications}\n"
                if state.clarifications
                else ""
            )
            + f"Research brief: {state.brief}\n"
            + (
                "User steering: " + " | ".join(state.steering) + "\n"
                if state.steering
                else ""
            )
            + (
                "Known contradictions: "
                + "; ".join(
                    str(item.get("summary") or item) for item in state.contradictions
                )
                + "\n"
                if state.contradictions
                else ""
            )
            + (
                "LIMITED SOURCES: no web search provider is configured; the evidence "
                "comes only from key-free scholarly and reference sources. Say so "
                "in Limitations.\n"
                if self._config.limited_sources
                else ""
            )
            + (
                f"The research stopped early at its {state.stopped_by_budget}; say "
                "so in Limitations.\n"
                if state.stopped_by_budget
                else ""
            )
            + f"\nEvidence notes by source:\n\n{self._evidence_text(notes, sources)}"
        )
        draft = await self._ask(
            prompts.synth_system(state.style),
            prompt,
            max_tokens=prompts.STYLE_MAX_TOKENS.get(state.style, 6_000),
            on_progress=lambda chars: self._emit(
                ResearchEvent("draft", {"chars": chars})
            ),
        )
        if not draft:
            raise _StageFailed(
                "report_failed",
                "The model returned an empty report; nothing to deliver.",
            )
        await self._stage("verify")

        def excerpts_for(number: int) -> list[str]:
            url = sources[number - 1].url
            return [note.excerpt or "" for note in notes if note.source == url]

        verified = await verify_report(draft, excerpts_for, len(sources), self._judge)
        self._emit(ResearchEvent("verification", verified.as_dict()))
        await self._stage("deliver")
        supported = verified.supported + verified.partial
        markdown = self._finish(verified.markdown, sources, verified.as_dict())
        self._stream(markdown)
        follow_ups = self._follow_ups(verified.markdown)
        grounded = supported > 0
        self.last_report = ResearchReport(
            markdown=markdown,
            sources=sources,
            verification=verified.as_dict(),
            grounded=grounded,
            limited_sources=self._config.limited_sources,
            basis=(
                "externally_verified"
                if grounded and not verified.unsupported
                else "mixed"
                if grounded
                else "model_knowledge"
            ),
            stopped_by_budget=state.stopped_by_budget,
            follow_ups=follow_ups,
            style=state.style,
            source_rules=self._policy.describe(),
        )
        if self._save_state is not None:
            await self._save_state("delivered", state.to_dict())

    def _follow_ups(self, markdown: str) -> list[str]:
        """What to research next, from the report (no extra model call)."""

        follow_ups = follow_ups_from(markdown, self._last_gaps)
        if follow_ups:
            self._emit(ResearchEvent("follow_ups", {"questions": follow_ups}))
        return follow_ups

    async def _deliver_without_evidence(self) -> None:
        """No evidence: an answer labelled as model knowledge, never a cited report.

        A run that stored no evidence must not complete as a sourced success
        (B-031). It still answers -- from the model's knowledge, labelled as
        such, with no citations -- and says why the sources came up empty.
        """

        state = self._state
        reason = (
            "No source could be read and quoted for this question"
            + (
                f" (the run stopped at its {state.stopped_by_budget})"
                if state.stopped_by_budget
                else ""
            )
            + "."
        )
        answer = await self._ask(
            prompts.ANSWER_SYSTEM,
            f"{reason} Answer from general knowledge, clearly labelled as model "
            f"knowledge that has not been verified, and say what sources would "
            f"settle it.\n\nQuestion: {state.question}",
            max_tokens=2_000,
        )
        markdown = (
            "> **Model knowledge — not verified.** " + reason + "\n\n" + answer.strip()
        )
        markdown = self._ensure_limitations(
            markdown,
            "No evidence was collected, so nothing in this answer is cited or checked "
            "against a source."
            + (
                " Only key-free sources were available (limited sources)."
                if self._config.limited_sources
                else ""
            )
            # The rules, or a source that would not open, may be why.
            + self._sources_note(),
        )
        self._stream(markdown)
        self.last_report = ResearchReport(
            markdown=markdown,
            sources=[],
            verification={"checked": 0, "supported": 0, "partial": 0, "unsupported": 0},
            grounded=False,
            limited_sources=self._config.limited_sources,
            basis="model_knowledge",
            stopped_by_budget=state.stopped_by_budget,
            follow_ups=self._follow_ups(answer),
            style=state.style,
            source_rules=self._policy.describe(),
        )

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
                prompts.JUDGE_SYSTEM, items, max_tokens=2_000, purpose="evaluation"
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

    # -- the delivered text ----------------------------------------------------------

    def _finish(
        self, markdown: str, sources: list[ReportSource], verification: dict[str, Any]
    ) -> str:
        checked = int(verification.get("checked") or 0)
        supported = int(verification.get("supported") or 0) + int(
            verification.get("partial") or 0
        )
        flagged = int(verification.get("unsupported") or 0)
        note = (
            f"Checked automatically: {supported} of {checked} cited claims are "
            "supported by the excerpts of the sources they cite"
            + (
                f"; {flagged} could not be and are marked *(unverified)*."
                if flagged
                else "."
            )
        )
        if self._config.limited_sources:
            note += (
                " **Limited sources:** no web search provider is configured, so this "
                "report draws only on key-free scholarly and reference sources."
            )
        if self._state.stopped_by_budget:
            note += (
                f" The research stopped early at its {self._state.stopped_by_budget}."
            )
        body = self._ensure_limitations(markdown.strip(), note + self._sources_note())
        listing = ["## Sources", ""]
        for source in sources:
            registered = self._notes.source_for(source.url)
            meta = registered.meta if registered else None
            if meta is not None and meta.kind == "file":
                # The user's file has no address to link to.
                listing.append(
                    f"[{source.number}] {source.title or 'Attached file'} — your file."
                )
                listing.append("")
                continue
            details = " · ".join(
                part
                for part in (
                    meta.publisher if meta else None,
                    meta.published_at[:10] if meta and meta.published_at else None,
                    _authority(source.url, meta),
                )
                if part
            )
            listing.append(
                f"[{source.number}] {source.title or source.url} — {details}. "
                f"<{source.url}>"
            )
            listing.append("")
        return body + "\n\n" + "\n".join(listing).rstrip() + "\n"

    @staticmethod
    def _ensure_limitations(markdown: str, note: str) -> str:
        """Add the verification note under "Limitations", creating the section."""

        match = _LIMITATIONS.search(markdown)
        if match is None:
            return markdown.rstrip() + "\n\n## Limitations and confidence\n\n" + note
        following = _HEADING.search(markdown, match.end())
        cut = following.start() if following else len(markdown)
        return (
            markdown[:cut].rstrip() + "\n\n" + note + "\n\n" + markdown[cut:].lstrip()
        ).rstrip()

    def _stream(self, markdown: str) -> None:
        for start in range(0, len(markdown), 240):
            self._emit(TextDeltaEvent(markdown[start : start + 240]))
        self._conversation.history.append(
            ChatMessage(role="assistant", content=markdown)
        )


__all__ = [
    "MAX_USER_SOURCES",
    "PipelineConfig",
    "ReportSource",
    "ResearchPipeline",
    "ResearchReport",
    "RunState",
    "SubQuestion",
    "UserFile",
    "UserFileLoader",
    "follow_ups_from",
    "user_urls",
]
