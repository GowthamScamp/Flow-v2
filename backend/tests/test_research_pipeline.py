"""The research pipeline around the staged engine (ADR-040): accounting,
follow-ups answered from earlier evidence, resume, and a stage that fails
without taking the run with it.

Reuses the role-answering model and fake search of ``test_research_engine``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.agent.content import content_text
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, StreamEvent
from app.research.pipeline import (
    PipelineConfig,
    RecordCall,
    ResearchPipeline,
    SaveState,
)
from app.research.presets import PRESETS, Preset
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry
from app.tools.research.all import worker_registry
from app.tools.research.notes import NotesStore
from app.usage import ModelCallRecord
from tests.test_research_engine import (
    QUESTION,
    FakeSearch,
    RoleModel,
    _model,
    _scaled,
    _text,
    _updates,
)

KERR_URL = "https://en.wikipedia.org/wiki/Kerr_metric"
KERR_TEXT = "The Kerr metric was discovered by Roy Kerr in 1963."


class RecordingModel(RoleModel):
    """Keeps every request; can fail the first evidence call."""

    def __init__(self, *, fail_evidence: bool = False, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.requests: list[CompletionRequest] = []
        self.fail_evidence = fail_evidence

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        system = content_text(request.messages[0].content)
        if self.fail_evidence and "extract evidence" in system:
            self.fail_evidence = False
            raise RuntimeError("a bug in one evidence batch")
        async for event in super().stream(request):
            yield event


def _build(
    model: RoleModel,
    search: FakeSearch,
    *,
    preset: Preset | None = None,
    notes: NotesStore | None = None,
    record_call: RecordCall | None = None,
    style: str = "chat",
    save_state: SaveState | None = None,
) -> tuple[ResearchPipeline, AgentLoop]:
    notes = notes or NotesStore()
    conversation = AgentLoop(
        model, ToolRegistry(ToolContext(notes=notes, search_provider=search)), "r"
    )
    pipeline = ResearchPipeline(
        orchestrator=model,
        worker=model,
        orchestrator_model=_model(),
        worker_model=_model(),
        record_call=record_call,
        conversation=conversation,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=preset or _scaled(PRESETS["standard"], 0.0125),
            limited_sources=False,
            web_search_available=True,
            style=style,
        ),
        save_state=save_state,
    )
    return pipeline, conversation


async def _run(pipeline: ResearchPipeline, message: str, **kwargs: Any) -> list[Any]:
    return [event async for event in pipeline.run_turn(message, **kwargs)]


def _earlier(url: str, text: str) -> NotesStore:
    """Notes from an earlier run in the same conversation."""

    notes = NotesStore()
    notes.begin_run()
    notes.register_source(url, text, title="Earlier source")
    notes.add(text, url, excerpt=text)
    notes.begin_run()
    return notes


async def test_every_model_call_is_booked_under_its_role():
    # B-078: the usage breakdown shows what a run spent where.
    records: list[ModelCallRecord] = []

    async def record(item: ModelCallRecord) -> None:
        records.append(item)

    pipeline, _ = _build(
        RoleModel(),
        FakeSearch(),
        preset=_scaled(PRESETS["deep"], 0.015),
        record_call=record,
        style="detailed",
    )
    await _run(pipeline, QUESTION)

    # The worker routes, extracts and writes; the reasoner plans and reflects.
    assert {"worker", "conversation"} <= {item.purpose for item in records}


async def test_no_research_request_carries_tools():
    """Spec 7.8: no model call in a run can act, so text in a page that
    tells it to run a command has nothing to run it with."""

    model = RecordingModel()
    pipeline, _ = _build(
        model, FakeSearch(), preset=_scaled(PRESETS["deep"], 0.015), style="detailed"
    )
    events = await _run(pipeline, QUESTION)

    assert model.requests and all(not request.tools for request in model.requests)
    assert not [event for event in events if event.type == "tool_call"]


async def test_a_failed_evidence_batch_leaves_the_run_standing():
    model = RecordingModel(fail_evidence=True)
    pipeline, _ = _build(model, FakeSearch())

    events = await _run(pipeline, QUESTION)

    assert not model.fail_evidence, "the failing batch ran"
    report = pipeline.last_report
    assert report is not None and report.grounded
    assert events[-1].type == "turn_end" and not events[-1].stopped


async def test_an_evidence_follow_up_with_relevant_evidence_is_answered_from_it():
    search = FakeSearch()
    notes = _earlier(KERR_URL, KERR_TEXT)
    pipeline, _ = _build(RoleModel(route="evidence"), search, notes=notes)

    text = _text(await _run(pipeline, "When was the Kerr metric discovered?"))

    assert search.queries == []
    assert pipeline.last_report is not None and pipeline.last_report.sources
    assert f"<{KERR_URL}>" in text


async def test_an_evidence_follow_up_with_nothing_relevant_is_researched():
    search = FakeSearch()
    notes = _earlier(
        "https://other.example/packaging",
        "Python packaging metadata lives in the pyproject file.",
    )
    pipeline, _ = _build(RoleModel(route="evidence"), search, notes=notes)

    await _run(pipeline, "When was the Kerr metric discovered?")

    assert search.queries, "it researched rather than answer from unrelated notes"
    assert pipeline.last_report is not None and pipeline.last_report.grounded


async def test_a_resumed_run_asks_its_question_again_with_its_evidence():
    notes = _earlier(KERR_URL, KERR_TEXT)
    kept = notes.all()
    pipeline, conversation = _build(RoleModel(), FakeSearch(), notes=NotesStore())

    events = await _run(
        pipeline,
        "resume",
        resume={"stage": "research", "state": {"question": QUESTION}},
        resume_notes=kept,
    )

    [resumed] = _updates(events, "resumed")
    assert resumed == {"stage": "research", "question": QUESTION}
    assert _updates(events, "run")[0]["question"] == QUESTION
    assert pipeline.last_report is not None and pipeline.last_report.grounded
    # A resumed run does not add a second copy of the user's question.
    assert not [message for message in conversation.history if message.role == "user"]


async def test_a_delivered_run_keeps_its_record_for_the_usage_page():
    saved: list[tuple[str, dict[str, Any]]] = []

    async def save(stage: str, state: dict[str, Any]) -> None:
        saved.append((stage, state))

    pipeline, _ = _build(RoleModel(), FakeSearch(), save_state=save)
    await _run(pipeline, QUESTION)

    stage, state = saved[-1]
    assert stage == "delivered" and state["question"] == QUESTION
    record = state["record"]
    assert record["mode"] == "standard" and record["format"] == "chat"
    assert record["searches"] == 3 and record["credits"] <= 4
    assert record["sources"] >= 1 and record["grounded"] is True
    assert 0 <= record["took_s"] <= record["budget_s"]
    assert isinstance(record["deadlines"], list)
