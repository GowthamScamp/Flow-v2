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
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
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
from ..llm.base import LLMClient
from ..tools.base import ToolContext
from ..tools.registry import ToolRegistry
from ..tools.research.notes import Note, NotesStore
from ..usage import CallModel, CallPurpose, ModelCallRecord
from . import prompts
from .presets import Preset, estimate_cost
from .quality import AUTHORITY_LABEL, classify, relevance_score
from .verify import Verdict, verify_report

Stage = Literal[
    "route", "clarify", "plan", "research", "reflect", "synthesize", "verify", "deliver"
]
RecordCall = Callable[[ModelCallRecord], Awaitable[None]]
WorkerTools = Callable[[ToolContext], ToolRegistry]
SaveState = Callable[[str, dict[str, Any]], Awaitable[None]]

_SKIP = re.compile(r"^\s*(skip|no|none|go ahead|just start|start)\b", re.IGNORECASE)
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


@dataclass
class PipelineConfig:
    preset: Preset
    #: No configured web search provider: key-free sources only.
    limited_sources: bool
    #: Any web search at all (including the built-in fallback).
    web_search_available: bool
    worker_concurrency: int = 3
    context_window: int = 48_000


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
        self._queue: asyncio.Queue[AgentEvent | None] = asyncio.Queue()
        self._cancel = CancelToken()
        self._children: set[CancelToken] = set()
        self._cost = 0.0
        self._started = time.monotonic()
        self._state = RunState()
        self._plan_decision: asyncio.Future[tuple[str, list[str]]] | None = None
        self._pending_clarify: str | None = None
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
    def awaiting_plan(self) -> bool:
        return self._plan_decision is not None and not self._plan_decision.done()

    def confirm_plan(self, brief: str | None, sub_questions: list[str] | None) -> bool:
        """Start the workers, with the user's edits to the plan."""

        if not self.awaiting_plan:
            return False
        assert self._plan_decision is not None
        edited = [" ".join(item.split())[:500] for item in sub_questions or []]
        self._plan_decision.set_result(
            (brief or self._state.brief, [item for item in edited if item])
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
            text = content_text(message) if not isinstance(message, str) else message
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
                await self._run(text.strip())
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

    async def _run(self, text: str) -> None:
        prior = [note for note in self._notes.all() if note.excerpt]
        if self._pending_clarify is not None:
            question = self._pending_clarify
            self._pending_clarify = None
            clarifications = "" if _SKIP.match(text) else text
        else:
            question, clarifications = text, ""
            await self._stage("route")
            route = prompts.parse_json_object(
                await self._ask(prompts.ROUTE_SYSTEM, self._route_prompt(text, prior))
            )
            mode = str(route.get("mode") or "research")
            if mode == "chat":
                await self._answer(text)
                return
            if mode == "evidence" and prior:
                self._notes.carry_forward(self._relevant(text, prior))
                self._state = RunState(question=text, preset=self._config.preset.name)
                await self._write_and_deliver()
                return
            questions = prompts.string_list(route.get("questions"), 3)
            if mode == "clarify" and questions and self._config.preset.clarify:
                await self._clarify(text, questions)
                return
        # Earlier, already-verified evidence in this conversation counts.
        self._notes.carry_forward(self._relevant(question, prior))
        self._state = RunState(
            question=question,
            clarifications=clarifications,
            preset=self._config.preset.name,
        )
        self._estimate()
        await self._plan()
        await self._research()
        await self._write_and_deliver()

    async def _resume(self, stage: str) -> None:
        # Asking to resume is consent to continue the run as planned.
        self._network_consent = True
        self._emit(
            ResearchEvent("resumed", {"stage": stage, "question": self._state.question})
        )
        if stage in {"plan", "route", "clarify"} or not self._state.sub_questions:
            await self._plan()
        if stage in {"plan", "research", "reflect"}:
            for item in self._state.sub_questions:
                if item.status in {"running", "failed"}:
                    item.status = "pending"
            await self._research()
        await self._write_and_deliver()

    def _route_prompt(self, text: str, prior: list[Note]) -> str:
        evidence = "\n".join(f"- {note.text}" for note in prior[-25:]) or "(none yet)"
        earlier = [
            content_text(message.content)[:400]
            for message in self._conversation.history[-7:-1]
            if message.role in {"user", "assistant"} and message.content
        ]
        return (
            f"Latest message:\n{text}\n\nRecent conversation:\n"
            + ("\n---\n".join(earlier) or "(none)")
            + f"\n\nEvidence already collected:\n{evidence}"
        )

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
            brief, edited = await self._plan_decision
        except asyncio.CancelledError:
            if self._cancel.cancelled:
                raise _Stopped from None
            raise
        finally:
            self._plan_decision = None
        self._check_cancel()
        self._state.brief = " ".join(brief.split())[:3_000] or self._state.brief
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
                await self._run_worker(item)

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
        steering = (
            "\nUser steering: " + " | ".join(self._state.steering)
            if self._state.steering
            else ""
        )
        failure: str | None = None
        summary: list[str] = []
        try:
            async for event in loop.run_turn(
                f"Research brief: {brief}\n\nYour sub-question: {item.text}{steering}",
                cancel=token,
            ):
                if event.type in {"tool_call", "tool_result", "retry"}:
                    self._emit(event)
                    if event.type == "tool_result":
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
        item.summary = "".join(summary).strip()[:600]
        item.status = "failed" if failure and not item.notes else "done"
        self._emit(
            ResearchEvent(
                "worker",
                {**asdict(item), "error": failure} if failure else asdict(item),
            )
        )

    def _question_context(self, question: str) -> ToolContext:
        base = self._conversation.tool_context
        policy = dict(base.permission_policy or {})
        if self._network_consent and policy.get("external_apis") == "ask":
            policy["external_apis"] = "allow"
        return replace(
            base,
            permission_policy=policy if base.permission_policy is not None else None,
            max_sources=self._config.preset.max_sources,
            question=question,
            plan=None,
            current_tool_call_id=None,
            current_tool_name=None,
            delivered_guidance=set(),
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
                    AUTHORITY_LABEL[classify(source.url)],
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
            prompts.SYNTH_SYSTEM,
            prompt,
            max_tokens=6_000,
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
        )
        if self._save_state is not None:
            await self._save_state("delivered", state.to_dict())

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
            ),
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
        body = self._ensure_limitations(markdown.strip(), note)
        listing = ["## Sources", ""]
        for source in sources:
            registered = self._notes.source_for(source.url)
            meta = registered.meta if registered else None
            details = " · ".join(
                part
                for part in (
                    meta.publisher if meta else None,
                    meta.published_at[:10] if meta and meta.published_at else None,
                    AUTHORITY_LABEL[classify(source.url)],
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
    "PipelineConfig",
    "ReportSource",
    "ResearchPipeline",
    "ResearchReport",
    "RunState",
    "SubQuestion",
]
