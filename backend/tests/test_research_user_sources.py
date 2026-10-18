"""A research run with the user's own sources, a chosen report style, site
rules and follow-up suggestions -- and the two pipeline fixes (B-083, B-084).

Reuses the role-answering fake model of ``test_research_pipeline``.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from app import attachments as attachments_module
from app.agent.content import TextPart, content_text
from app.agent.events import ToolCall
from app.agent.loop import AgentLoop
from app.attachments import AttachmentService
from app.llm.base import CompletionRequest, StreamEvent, StreamTextDelta
from app.memory.db import SessionStore
from app.research import prompts
from app.research.pipeline import (
    MAX_USER_SOURCES,
    PipelineConfig,
    ResearchPipeline,
    UserFile,
    UserFileLoader,
    follow_ups_from,
    user_urls,
)
from app.research.presets import resolve
from app.research.sources import SourcePolicy
from app.tools.base import ToolContext
from app.tools.registry import ToolRegistry
from app.tools.research.all import worker_registry
from app.tools.research.notes import NotesStore
from app.tools.research.read_source import ReadSourceTool, best_passages
from app.usage import CallModel
from app.ws import research_file_loader
from tests.test_research_pipeline import (
    EXCERPT,
    PAGE_URL,
    RoleModel,
    _collect,
    _done,
    _research,
    corpus,
)

FILE_TEXT = (
    "Pilot review, internal notes.\n"
    + "Background on the support desk and its staffing. " * 40
    + "\nResult: the pilot reduced support tickets by 18 percent in Q3.\n"
    + "Appendix with unrelated figures. " * 40
)
FILE_EXCERPT = "the pilot reduced support tickets by 18 percent in Q3"
FILE = UserFile(id="f1", name="notes.txt", text=FILE_TEXT, kind="text")


class SourcesModel(RoleModel):
    """RoleModel that records what each role was asked, can write a set
    report, and whose workers can research a file instead of the page."""

    def __init__(
        self,
        *,
        worker_source: str = PAGE_URL,
        report: str | None = None,
        gaps: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.worker_source = worker_source
        self.report = report
        self.gaps = gaps
        self.route_prompts: list[str] = []
        self.plan_prompts: list[str] = []
        self.writer: list[tuple[str, int | None]] = []
        self.read_results: list[str] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        system = content_text(request.messages[0].content)
        user = next(
            content_text(m.content) for m in request.messages if m.role == "user"
        )
        text: str | None = None
        if "decide how a research assistant" in system:
            self.route_prompts.append(user)
        elif "plan a research investigation" in system:
            self.plan_prompts.append(user)
        elif "write a research report" in system:
            self.writer.append((system, request.max_tokens))
            text = self.report
        elif "review evidence" in system and self.gaps is not None:
            text = json.dumps({"saturated": True, "gaps": self.gaps})
        elif "You are a research worker" in system and self.worker_source != PAGE_URL:
            self.worker_prompts.append(user)
            tools = [m for m in request.messages if m.role == "tool"]
            self.read_results.extend(content_text(m.content) for m in tools[-1:])
            calls: list[ToolCall] = []
            if not tools:
                arguments = {"source": self.worker_source, "find": "support tickets"}
                calls = [ToolCall("w-read", "read_source", json.dumps(arguments))]
            elif len(tools) == 1:
                note = {
                    "text": "The pilot cut support tickets by 18% in Q3.",
                    "source": self.worker_source,
                    "excerpt": FILE_EXCERPT,
                }
                calls = [ToolCall("w-note", "save_note", json.dumps(note))]
            if calls:
                yield _done(calls=calls)
                return
            text = "Found the result in the user's notes."
        if text is None:
            async for event in super().stream(request):
                yield event
            return
        yield StreamTextDelta(delta=text)
        yield _done(text)


def _build(
    model: RoleModel,
    *,
    preset: str = "quick",
    review_plan: bool | None = None,
    load_files: UserFileLoader | None = None,
    notes: NotesStore | None = None,
    **config: Any,
) -> tuple[ResearchPipeline, AgentLoop, NotesStore]:
    notes = notes or NotesStore()
    notes.begin_run()
    ctx = ToolContext(
        notes=notes, page_fetcher=corpus, permission_policy={"external_apis": "ask"}
    )
    conversation = AgentLoop(model, ToolRegistry(ctx), "research")
    pipeline = ResearchPipeline(
        orchestrator=model,
        worker=model,
        orchestrator_model=CallModel(),
        worker_model=CallModel(),
        record_call=None,
        conversation=conversation,
        notes=notes,
        worker_tools=worker_registry,
        config=PipelineConfig(
            preset=resolve(preset, review_plan=review_plan),
            limited_sources=False,
            web_search_available=False,
            **config,
        ),
        load_files=load_files,
    )
    return pipeline, conversation, notes


def _loader(*files: UserFile) -> UserFileLoader:
    async def load(ids: list[str]) -> list[UserFile]:
        return [item for item in files if item.id in ids]

    return load


def _with_files(question: str, *references: tuple[str, str]) -> list[Any]:
    return [
        TextPart(text=question),
        *(TextPart(text=f"attachment:{id_}\n{name}") for id_, name in references),
    ]


# -- B-083: a clarify answer that starts like a skip ---------------------------


def test_an_answer_that_starts_with_no_is_kept_as_the_clarification():
    model = SourcesModel(route="clarify")
    pipeline, _conversation, _notes = _build(
        model, preset="standard", review_plan=False
    )
    asyncio.run(_collect(pipeline, "Best language for a CLI?"))
    asyncio.run(_collect(pipeline, "No preference -- but it must run on Windows"))

    assert (
        "The user clarified: No preference -- but it must run on Windows"
        in (model.plan_prompts[0])
    )


@pytest.mark.parametrize("reply", ["skip", "No.", "go ahead please", "start!"])
def test_a_bare_skip_still_starts_with_defaults(reply):
    model = SourcesModel(route="clarify")
    pipeline, _conversation, _notes = _build(
        model, preset="standard", review_plan=False
    )
    asyncio.run(_collect(pipeline, "Best language for a CLI?"))
    asyncio.run(_collect(pipeline, reply))

    assert "clarified" not in model.plan_prompts[0]


# -- B-084: an evidence follow-up with no relevant evidence --------------------


def _prior_note(notes: NotesStore, url: str, text: str) -> None:
    notes.register_source(url, text, title="Earlier source")
    notes.add(text, url, excerpt=text)


def test_an_evidence_follow_up_with_nothing_relevant_is_researched():
    notes = NotesStore()
    _prior_note(
        notes,
        "https://other.example/packaging",
        "Python packaging metadata lives in the pyproject file.",
    )
    model = SourcesModel(route="evidence")
    pipeline, _conversation, _notes = _build(model, notes=notes)
    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    assert _research(events, "plan"), "it researched rather than answer from memory"
    report = pipeline.last_report
    assert report is not None and report.basis != "model_knowledge"
    assert "May 15, 2015 [1]" in report.markdown


def test_an_evidence_follow_up_with_relevant_evidence_is_answered_from_it():
    notes = NotesStore()
    _prior_note(notes, PAGE_URL, f"{EXCERPT}, after years at Mozilla Research.")
    model = SourcesModel(route="evidence")
    pipeline, _conversation, _notes = _build(model, notes=notes)
    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    assert not _research(events, "plan")
    assert pipeline.last_report is not None and pipeline.last_report.sources


# -- the user's files -----------------------------------------------------------


def test_attached_files_are_read_cited_and_listed_as_the_users_own():
    model = SourcesModel(worker_source="attachment:f1")
    pipeline, _conversation, notes = _build(model, load_files=_loader(FILE))
    events = asyncio.run(
        _collect(
            pipeline, _with_files("What did the pilot change?", ("f1", "notes.txt"))
        )
    )

    [status] = _research(events, "user_sources")[-1]["sources"]
    assert status == {
        "kind": "file",
        "source": "attachment:f1",
        "name": "notes.txt",
        "status": "read",
        "chars": len(FILE_TEXT),
    }
    # The question is what the user typed, not the file's reference.
    assert model.route_prompts[0].startswith("Latest message:\nWhat did the pilot")
    assert "attached 1 file(s)" in model.route_prompts[0]
    assert model.plan_prompts[0].startswith("Question: What did the pilot change?\n")
    assert 'notes.txt (your file): source "attachment:f1"' in model.plan_prompts[0]
    assert 'source "attachment:f1"' in model.worker_prompts[0]
    assert "read_source" in model.worker_prompts[0]
    # The worker found the passage deep in the file and quoted it.
    assert any("18 percent" in result for result in model.read_results)
    [note] = notes.run_notes()
    assert note.source == "attachment:f1"

    report = pipeline.last_report
    assert report is not None
    assert "[1] notes.txt — your file." in report.markdown
    assert "<attachment:" not in report.markdown


def test_images_and_missing_files_are_reported_rather_than_researched():
    image = UserFile(id="img", name="photo.png", text="", kind="image")
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(model, load_files=_loader(image))
    events = asyncio.run(
        _collect(
            pipeline,
            _with_files(
                "When was Rust 1.0 released?", ("img", "photo.png"), ("gone", "x.md")
            ),
        )
    )

    statuses = _research(events, "user_sources")[-1]["sources"]
    assert [(s["source"], s["status"], s["detail"]) for s in statuses] == [
        ("attachment:img", "skipped", "an image: research reads text only"),
        ("attachment:gone", "failed", "it is no longer available"),
    ]
    report = pipeline.last_report
    assert report is not None
    assert (
        "Of your own sources, these could not be read: photo.png (an image: "
        "research reads text only); Attached file (it is no longer available)."
    ) in report.markdown


def test_files_sent_with_a_question_survive_its_clarifying_questions():
    model = SourcesModel(route="clarify", worker_source="attachment:f1")
    pipeline, _conversation, _notes = _build(
        model, preset="standard", review_plan=False, load_files=_loader(FILE)
    )
    asyncio.run(_collect(pipeline, _with_files("What changed?", ("f1", "notes.txt"))))
    events = asyncio.run(_collect(pipeline, "skip"))

    assert _research(events, "user_sources")[-1]["sources"][0]["status"] == "read"
    assert pipeline.last_report is not None
    assert "notes.txt — your file." in pipeline.last_report.markdown


# -- links the user gives --------------------------------------------------------


def test_a_link_in_the_question_is_read_first_even_outside_the_site_rules():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(
        model, source_policy=SourcePolicy.build(only=["who.int"])
    )
    events = asyncio.run(
        _collect(pipeline, f"What does {PAGE_URL}, the history page, say?")
    )

    [status] = _research(events, "user_sources")[-1]["sources"]
    assert status["kind"] == "link" and status["status"] == "read"
    assert status["name"] == "Rust history"
    assert (
        f"{PAGE_URL} (a page you chose, read after the plan)" in (model.plan_prompts[0])
    )
    assert (
        f'Rust history (a page you chose): source "{PAGE_URL}"'
        in (model.worker_prompts[0])
    )
    assert pipeline.last_report is not None and pipeline.last_report.grounded


def test_a_link_turns_a_chat_reply_into_a_research_run():
    model = SourcesModel(route="chat")
    pipeline, _conversation, _notes = _build(model)
    events = asyncio.run(_collect(pipeline, f"Thoughts on {PAGE_URL}?"))

    assert _research(events, "plan") and pipeline.last_report is not None


def test_the_plan_review_can_change_the_pages_to_read_first():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(model, preset="standard")

    async def scenario() -> list[Any]:
        events: list[Any] = []
        async for event in pipeline.run_turn("When was Rust 1.0 released?"):
            events.append(event)
            if (
                event.type == "research"
                and event.kind == "plan"
                and event.data["awaiting_confirmation"]
            ):
                assert event.data["source_urls"] == []
                assert pipeline.confirm_plan(None, None, [PAGE_URL, "ftp://no"])
        return events

    events = asyncio.run(asyncio.wait_for(scenario(), timeout=30))
    [status] = _research(events, "user_sources")[-1]["sources"]
    assert status["source"] == PAGE_URL and status["status"] == "read"


def test_a_link_that_cannot_be_read_is_said_so():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(model)
    events = asyncio.run(
        _collect(pipeline, "Is https://missing.example/page right about Rust?")
    )

    [status] = _research(events, "user_sources")[-1]["sources"]
    assert status["status"] == "failed" and "not in corpus" in status["detail"]
    assert pipeline.last_report is not None
    assert "could not be read: https://missing.example/page" in (
        pipeline.last_report.markdown
    )


# -- styles, rules, follow-ups -----------------------------------------------------


def test_a_report_style_shapes_the_plan_and_the_report():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(model, style="brief")
    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    assert prompts.STYLE_PLAN_HINT["brief"] in model.plan_prompts[0]
    [(system, max_tokens)] = model.writer
    assert "under 350 words" in system and max_tokens == 2_500
    assert _research(events, "plan")[-1]["style"] == "brief"
    assert pipeline.last_report is not None and pipeline.last_report.style == "brief"


@pytest.mark.parametrize("style", prompts.REPORT_STYLES)
def test_every_style_keeps_the_writer_rules_and_limitations(style):
    system = prompts.synth_system(style)
    assert system.startswith("You write a research report from the evidence notes")
    assert "Limitations and confidence" in system
    assert "Gaps and next steps" in system
    assert prompts.STYLE_MAX_TOKENS[style] >= 2_500


def test_source_rules_reach_the_planner_the_workers_and_the_limitations():
    model = SourcesModel()
    # (A date rule would refuse the 2015 history page.)
    policy = SourcePolicy.build(only=["example.org"], exclude=["x.com"])
    pipeline, _conversation, _notes = _build(model, source_policy=policy)
    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    rules = "Source rules for this run: Use only these sites: example.org."
    assert rules in model.plan_prompts[0] and rules in model.worker_prompts[0]
    report = pipeline.last_report
    assert report is not None and report.source_rules == policy.describe()
    assert "Only these sites were used: example.org." in report.markdown
    assert _research(events, "plan")[-1]["source_rules"] == policy.instructions()


def test_a_run_the_rules_left_without_evidence_says_why():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(
        model, source_policy=SourcePolicy.build(recency="year")
    )
    asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    report = pipeline.last_report
    assert report is not None and report.basis == "model_knowledge"
    assert "Only material from the past year was used" in report.markdown


REPORT_WITH_NEXT_STEPS = (
    "## Question\nWhen was Rust 1.0 released?\n\n"
    "## Key findings\n- Rust 1.0 was released on May 15, 2015 [1].\n\n"
    "## Limitations and confidence\nHigh.\n\n"
    "## Gaps and next steps\n"
    "- How did the **edition system** change stability guarantees after 1.0 [1]?\n"
    "- Too short\n"
    "1. Which companies adopted Rust in production first?\n"
)


def test_follow_ups_come_from_the_reports_next_steps():
    model = SourcesModel(report=REPORT_WITH_NEXT_STEPS)
    pipeline, _conversation, _notes = _build(model)
    events = asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    expected = [
        "How did the edition system change stability guarantees after 1.0?",
        "Which companies adopted Rust in production first?",
    ]
    assert _research(events, "follow_ups") == [{"questions": expected}]
    assert pipeline.last_report is not None
    assert pipeline.last_report.follow_ups == expected


def test_follow_ups_fall_back_to_the_last_reflections_gaps():
    model = SourcesModel(gaps=["Rust 1.0 standard library stability guarantees"])
    pipeline, _conversation, _notes = _build(model, preset="standard")
    pipeline.configure(
        PipelineConfig(
            preset=resolve("standard", review_plan=False),
            limited_sources=False,
            web_search_available=False,
        )
    )
    asyncio.run(_collect(pipeline, "When was Rust 1.0 released?"))

    assert pipeline.last_report is not None
    assert pipeline.last_report.follow_ups == [
        "Rust 1.0 standard library stability guarantees"
    ]


def test_a_resumed_run_keeps_its_style_and_rules():
    model = SourcesModel()
    pipeline, _conversation, _notes = _build(model)
    state = {
        "question": "When was Rust 1.0 released?",
        "brief": "Find it.",
        "sub_questions": [{"id": 1, "text": "When was Rust 1.0 released?"}],
        "style": "comparison",
        "policy": {"only": ["example.org"]},
    }
    asyncio.run(
        _collect(pipeline, "resume", resume={"stage": "research", "state": state})
    )

    assert "## Comparison" in model.writer[0][0]
    assert "Use only these sites: example.org." in model.worker_prompts[0]


@pytest.mark.parametrize(
    ("markdown", "fallback", "expected"),
    [
        (
            "## Open questions\n* What about `async` runtimes in embedded use? [2]\n",
            [],
            ["What about async runtimes in embedded use?"],
        ),
        (
            "## What would change the verdict\n"
            "- A primary record of the 2015 announcement *(unverified)*\n",
            [],
            ["A primary record of the 2015 announcement"],
        ),
        (
            "## Key findings\n- A long enough finding [1].\n",
            ["A gap  to research"],
            ["A gap to research"],
        ),
        (
            "## Next steps\n"
            + "".join(f"- Follow-up number {n} here\n" for n in range(5)),
            [],
            [f"Follow-up number {n} here" for n in range(3)],
        ),
    ],
)
def test_follow_up_extraction(markdown, fallback, expected):
    assert follow_ups_from(markdown, fallback) == expected


def test_links_in_a_question_are_deduplicated_cleaned_and_capped():
    question = (
        "Compare https://a.example/x, https://a.example/x and "
        "(https://b.example/y). Also ftp://c.example/z."
    )
    assert user_urls(question, ["https://given.example/"]) == [
        "https://given.example/",
        "https://a.example/x",
        "https://b.example/y",
    ]
    many = " ".join(f"https://s{n}.example/" for n in range(15))
    assert len(user_urls(many)) == MAX_USER_SOURCES


# -- read_source -------------------------------------------------------------------


def _read(args: dict[str, Any], notes: NotesStore) -> Any:
    return asyncio.run(ReadSourceTool().execute(args, ToolContext(notes=notes)))


def test_read_source_reads_on_and_finds_passages():
    notes = NotesStore()
    notes.begin_run()
    notes.register_source("attachment:f1", FILE_TEXT, title="notes.txt")

    found = _read({"source": "attachment:f1", "find": "support tickets"}, notes)
    assert found.ok and FILE_EXCERPT in found.output
    assert "[offset " in found.output and "[BEGIN EXTERNAL SOURCE" in found.output

    first = _read({"source": "attachment:f1", "max_chars": 500}, notes)
    assert "continue with offset=500" in first.output
    rest = _read({"source": "attachment:f1", "offset": len(FILE_TEXT) - 10}, notes)
    assert "[end of the source]" in rest.output
    past = _read({"source": "attachment:f1", "offset": len(FILE_TEXT) + 1}, notes)
    assert "past its end" in past.output


def test_read_source_reads_only_what_this_run_has_read():
    notes = NotesStore()
    notes.register_source("https://old.example/", "Earlier text.", title="Old")
    notes.begin_run()
    assert not _read({"source": "https://old.example/"}, notes).ok
    assert not _read({"source": "https://never.example/"}, notes).ok
    assert not asyncio.run(ReadSourceTool().execute({"source": "x"}, ToolContext())).ok


def test_best_passages_prefer_the_phrase_and_keep_reading_order():
    text = (
        ("filler words here. " * 200)
        + "the exact phrase lives here. "
        + ("more filler. " * 200)
    )
    [(offset, passage)] = best_passages(text, "exact phrase", count=1)
    assert "exact phrase" in passage and text[offset:].startswith(passage[:20])
    assert best_passages(text, "the and for") == []


# -- reading the user's attachments ---------------------------------------------


def test_attachment_text_is_read_for_research(tmp_path: Path, monkeypatch):
    async def extracted(data: bytes, *, limits: Any) -> tuple[str, str, int]:
        return "Text inside the PDF.", "Title", 1

    monkeypatch.setattr(attachments_module, "pdf_extract_isolated", extracted)
    store = SessionStore(tmp_path / "code_chat.db")
    service = AttachmentService(store, tmp_path / "attachments")

    async def scenario() -> tuple[list[UserFile], list[UserFile]]:
        session = await store.create_session("research", "Files")
        other = await store.create_session("research", "Other")
        text = await service.add(
            filename="notes.md", data=b"# Notes\n", session_id=session
        )
        pdf = await service.add(
            filename="paper.pdf", data=b"%PDF-1.7\n", session_id=session
        )
        image = await service.add(
            filename="photo.png",
            data=b"\x89PNG\r\n\x1a\n" + b"0" * 10,
            session_id=session,
        )
        foreign = await service.add(filename="x.md", data=b"secret", session_id=other)
        monkeypatch.setattr("app.ws.attachment_service", lambda _store=None: service)
        load = research_file_loader(store, session)
        ids = [text.id, pdf.id, image.id, foreign.id, "missing"]
        return await load(ids), await load([])

    files, none = asyncio.run(scenario())
    assert [(item.name, item.kind, item.text) for item in files] == [
        ("notes.md", "text", "# Notes\n"),
        ("paper.pdf", "pdf", "Text inside the PDF."),
        ("photo.png", "image", ""),
    ]
    assert none == []
