"""Research turned on and off in a task that already has messages (2026-12-26).

It used to start a new task. Real sockets on the real app, with a scripted model and a
scripted search engine.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import api_v1, services
from app import config as config_module
from app import ws as ws_module
from app.access.taint import Taint
from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.main import app
from app.memory.db import SessionStore
from app.memory.recovery import CUT_OFF_CODE
from app.memory.tree import PathEntry
from app.research import scholarly
from app.research.writer import lists_pages
from app.run_registry import cancel_session_run
from app.search.base import SearchFilters, SearchResult
from app.settings import MemorySecretStore
from tests.test_research_engine import PAGES, FakeSearch, RoleModel

WIKI = "https://en.wikipedia.org/wiki/Kerr_metric"
OTHER = "https://example.org/rice"
RICE = (
    "Rice exports",
    "Rice is grown in flooded fields in the delta. The delta exported 40 tonnes "
    "of rice in 1990 through the harbour.",
)


class _Search(FakeSearch):
    """Finds one page for rice and the others for anything else."""

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        if "rice" not in query.lower():
            return await super().search(query, max_results=max_results, filters=filters)
        self.queries.append((query, filters))
        return [SearchResult(title=RICE[0], url=OTHER, snippet=RICE[1])]


class _Model(RoleModel):
    """Every research stage, and in a normal turn first the calls it was given."""

    name = "scripted"

    def __init__(self) -> None:
        super().__init__()
        self.requests: list[CompletionRequest] = []
        self.calls: list[ToolCall] = []
        #: Called when the writer is asked, once it has written ``begun``.
        self.on_write: Any = None
        self.begun = ""

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        system = content_text(request.messages[0].content)
        if self.on_write is not None and "write a research answer" in system:
            if self.begun:
                yield StreamTextDelta(delta=self.begun)
            await self.on_write()
        if self.calls and request.tools:
            calls, self.calls = self.calls, []
            yield StreamDone(
                CompletionResult(
                    message=ChatMessage(role="assistant", tool_calls=calls),
                    stop_reason="tool_calls",
                )
            )
            return
        if "route a research question" in system:
            asked = content_text(request.messages[-1].content).rpartition("Question: ")
            reply = json.dumps({"mode": "research", "queries": [asked[2]]})
            yield StreamTextDelta(delta=reply)
            yield StreamDone(
                CompletionResult(
                    message=ChatMessage(role="assistant", content=reply),
                    stop_reason="end_turn",
                )
            )
            return
        async for event in super().stream(request):
            yield event

    async def aclose(self) -> None:
        return None

    def newest(self) -> list[ChatMessage]:
        return self.requests[-1].messages

    def read(self) -> str:
        return "\n".join(content_text(message.content) for message in self.newest())


class _App:
    def __init__(self, client: TestClient, model: _Model, search: _Search) -> None:
        self.client, self.model, self.search = client, model, search

    @property
    def store(self) -> SessionStore:
        return SessionStore(config_module.config.db_path)

    def task(self, mode: str = "work", **extra: Any) -> str:
        made = self.client.post("/api/v1/sessions", json={"mode": mode, **extra})
        assert made.status_code == 201, made.text
        return made.json()["id"]

    def patch(self, task: str, **fields: Any) -> Any:
        return self.client.patch(f"/api/v1/sessions/{task}", json=fields)

    def turn(self, task: str, mode: str) -> dict[str, Any]:
        changed = self.patch(task, mode=mode)
        assert changed.status_code == 200, changed.text
        return changed.json()

    def open(self, task: str) -> Any:
        return self.client.websocket_connect(f"/api/v2/ws?session_id={task}")

    def ask(self, task: str, text: str, **parts: Any) -> list[dict[str, Any]]:
        """One turn over a connection of its own, as after a switch."""

        with self.open(task) as ws:
            _until(ws, "ready")
            return _ask(ws, text, **parts)

    def path(self, task: str) -> list[PathEntry]:
        return asyncio.run(self.store.path(task))

    def chat(self, task: str) -> list[tuple[str, str]]:
        return [
            (entry.message.role, content_text(entry.message.content))
            for entry in self.path(task)
        ]

    def private(self) -> None:
        settings = self.client.get("/api/v1/settings").json()
        settings["privacy"]["retain_history"] = False
        assert self.client.put("/api/v1/settings", json=settings).status_code == 200


def _until(ws: Any, *types: str) -> dict[str, Any]:
    while True:
        event = ws.receive_json()
        if event["type"] in types:
            return event


def _to_the_end(ws: Any) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    while not events or events[-1]["type"] != "run_completed":
        events.append(ws.receive_json())
    return events


def _ask(ws: Any, text: str, **parts: Any) -> list[dict[str, Any]]:
    ws.send_json({"type": "prompt", "text": text, "web_search": "auto", **parts})
    events = _to_the_end(ws)
    assert events[-1]["payload"]["status"] == "completed", events[-1]["payload"]
    return events


@pytest.fixture
def flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_App]:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "same-task")
    services.reset_services()

    async def no_papers(query: str, limit: int, since: object) -> list[scholarly.Paper]:
        return []

    monkeypatch.setitem(scholarly.PAPER_SOURCES, "openalex", no_papers)
    monkeypatch.setitem(scholarly.PAPER_SOURCES, "arxiv", no_papers)
    monkeypatch.setitem(PAGES, OTHER, RICE)
    model, search = _Model(), _Search()
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *_a, **_o: model)
    monkeypatch.setattr(
        ws_module,
        "_optional_search_runtime",
        lambda *_a: (search, "engine", None, "model_knowledge", None),
    )
    headers = {"Authorization": "Bearer same-task"}
    with TestClient(app, headers=headers) as client:
        made = client.post(
            "/api/v1/providers",
            json={
                "id": "local",
                "name": "Ollama",
                "kind": "ollama",
                "model": "scripted",
                "context_window": 262_144,
                "capabilities": {"tool_calling": True},
            },
        )
        assert made.status_code == 201, made.text
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "local"
        settings["onboarding_completed"] = True
        settings["chat"]["auto_titles"] = False
        assert client.put("/api/v1/settings", json=settings).status_code == 200
        yield _App(client, model, search)
    services.reset_services()


# ---- the change itself ------------------------------------------------------------


def test_a_task_turns_research_on_and_off_again(flow):
    task = flow.task(title="Named", settings={"model": "other", "thinking": True})
    before = flow.client.get(f"/api/v1/sessions/{task}").json()

    on = flow.turn(task, "research")
    assert on["mode"] == "research"
    # Everything else is as it was, its place among the recent tasks too.
    for name in (
        "title",
        "provider",
        "permission",
        "settings",
        "requires_rebind",
        "updated_at",
    ):
        assert on[name] == before[name], name

    assert flow.turn(task, "work")["mode"] == "chat"
    assert flow.turn(task, "chat")["mode"] == "chat"


def test_other_changes_leave_the_kind_of_task_alone(flow):
    task = flow.task("research")
    assert flow.patch(task, title="Named").json()["mode"] == "research"
    assert flow.patch(task, mode=None).json()["mode"] == "research"


@pytest.mark.parametrize("kind", ["coding", "skeleton"])
def test_only_a_task_in_work_can_change(flow, tmp_path, kind):
    folder = tmp_path / "project"
    folder.mkdir()
    made = flow.client.post(
        "/api/v1/workspaces", json={"name": "Project", "path": str(folder)}
    )
    session = flow.task(kind, workspace_id=made.json()["id"])

    for mode in ("chat", "research"):
        refused = flow.patch(session, mode=mode, title="Not taken")
        assert refused.status_code == 409
        body = refused.json()
        assert (body["code"], body["detail"]["code"]) == ("mode_fixed", "mode_fixed")
        assert body["message"].startswith("Only a task in Work can turn Research")
    row = flow.client.get(f"/api/v1/sessions/{session}").json()
    assert (row["mode"], row["title"]) == (kind, "(untitled)")


@pytest.mark.parametrize("mode", ["coding", "skeleton", "deep", 1])
def test_a_task_cannot_become_anything_else(flow, mode):
    task = flow.task()
    refused = flow.patch(task, mode=mode)
    assert refused.status_code == 422
    assert refused.json()["code"] == "validation_error"


def test_a_running_task_stays_what_it_is(flow, monkeypatch):
    task = flow.task()
    monkeypatch.setattr(api_v1, "session_run_active", lambda _id: True)

    refused = flow.patch(task, mode="research")
    assert refused.status_code == 409
    assert refused.json()["detail"] == {
        "code": "session_busy",
        "message": "Stop this task first, then turn Research on.",
    }
    both = flow.patch(task, mode="research", permission_mode="ask_only")
    assert both.json()["detail"]["message"] == (
        "Stop this task first, then change its model, folder or permissions and turn "
        "Research on."
    )
    # What it is already asks for nothing.
    assert flow.patch(task, mode="work").status_code == 200


def test_a_run_that_starts_meanwhile_keeps_the_kind_it_had(flow, monkeypatch):
    task = flow.task()
    answers = iter([False, True])
    with monkeypatch.context() as patched:
        patched.setattr(api_v1, "session_run_active", lambda _id: next(answers))
        assert flow.patch(task, mode="research").status_code == 409
    assert flow.client.get(f"/api/v1/sessions/{task}").json()["mode"] == "chat"


def test_a_task_without_a_model_asks_for_one_in_research(flow):
    task = asyncio.run(flow.store.create_session("chat"))
    assert flow.turn(task, "research")["requires_rebind"] is True
    assert flow.turn(task, "chat")["requires_rebind"] is False


def test_a_window_opened_before_the_change_runs_nothing(flow):
    task = flow.task()
    with flow.open(task) as ws:
        _until(ws, "ready")
        flow.turn(task, "research")
        ws.send_json({"type": "prompt", "text": "What is the Kerr metric?"})
        refused = _until(ws, "error", "run_completed")
        assert refused["type"] == "error"
        assert refused["payload"]["code"] == "session_sync_pending"
        assert "was changed" in refused["payload"]["message"]
        assert ws.receive()["type"] == "websocket.close"
    assert flow.model.requests == []
    assert flow.chat(task) == []


# ---- one chat, both ways ----------------------------------------------------------


def test_what_the_task_was_allowed_and_remembers_stays(flow, tmp_path):
    task = flow.task()
    flow.ask(task, "hello there")
    grants, _taint = ws_module._TASK_ACCESS[task]
    grants.grant_folder(tmp_path, "edit", "task")
    asyncio.run(flow.store.update_session(task, context_summary="Earlier: colours."))

    flow.turn(task, "research")
    flow.ask(task, "When was the Kerr metric discovered and by whom?")
    flow.turn(task, "chat")
    with flow.open(task) as ws:
        ready = _until(ws, "ready")["payload"]

    assert ready["context_summary"] == "Earlier: colours."
    again, _taint = ws_module._TASK_ACCESS[task]
    assert again.folder_level(tmp_path / "a.txt") == "edit"


def _reports(flow: _App, task: str) -> list[dict[str, Any]]:
    listed = flow.client.get(f"/api/v1/sessions/{task}/artifacts").json()["artifacts"]
    return [item for item in listed if item["kind"] == "report"]


def test_each_turn_reads_the_ones_before_it_whatever_they_were(flow):
    task = flow.task()
    flow.model.calls = [
        ToolCall(id="c1", name="web_search", arguments='{"query": "kerr"}')
    ]
    flow.ask(task, "Tell me about the Kerr metric and black holes")

    flow.turn(task, "research")
    asked = len(flow.model.requests)
    flow.ask(task, "research this further")
    stages = flow.model.requests[asked:]
    router = "\n".join(content_text(item.content) for item in stages[0].messages)
    assert "User: Tell me about the Kerr metric and black holes" in router
    # A tool's call or result means nothing to a stage, and providers refuse either
    # one without the other.
    assert not any(
        message.role == "tool" or message.tool_calls
        for request in stages
        for message in request.messages
    )

    flow.turn(task, "work")
    flow.ask(task, "summarise that")
    read = flow.model.newest()
    assert [message.role for message in read if message.role != "system"] == [
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
        "assistant",
        "user",
    ]
    answer = content_text(read[-2].content)
    assert "discovered by Roy Kerr in 1963 [1]" in answer
    assert f"<{WIKI}>" in answer and "## Sources" in answer
    assert flow.model.requests[-1].tools, "its tools are back"

    flow.turn(task, "research")
    flow.ask(task, "How much rice did the delta export in 1990?")
    assert [role for role, _ in flow.chat(task)].count("user") == 4


def test_each_answer_keeps_its_own_sources(flow):
    # The numbers start at 1 in every answer; each must lead to its own page, also
    # when the evidence was read in again between them.
    task = flow.task("research")
    flow.ask(task, "When was the Kerr metric discovered and by whom?")
    flow.turn(task, "chat")
    flow.ask(task, "thanks, and now?")
    flow.turn(task, "research")
    flow.ask(task, "How much rice did the delta export in 1990?")

    pages: list[dict[int, str]] = []
    for report in reversed(_reports(flow, task)):
        cited = flow.client.get(f"/api/v1/reports/{report['id']}/citations").json()[
            "citations"
        ]
        urls = {
            source["id"]: source["url"]
            for source in flow.client.get(f"/api/v1/sessions/{task}/sources").json()[
                "sources"
            ]
        }
        pages.append(
            {item["citation_number"]: urls[item["source_id"]] for item in cited}
        )
        for number, url in pages[-1].items():
            assert f"[{number}]" in report["content"]
            listed = next(
                line
                for line in report["content"].splitlines()
                if line.startswith(f"[{number}] ")
            )
            assert url in listed
    assert len(pages) == 2
    assert pages[0][1] == WIKI and pages[1][1] == OTHER


def test_a_whole_report_is_read_once_research_is_off(flow):
    # Deep puts the report in its panel and a summary in the chat.
    task = flow.task("research")
    flow.ask(
        task,
        "When was the Kerr metric discovered and by whom?",
        research={"preset": "deep", "style": "detailed"},
    )
    [report] = _reports(flow, task)
    shown = flow.chat(task)[-1][1]
    assert "## Methodology" in report["content"] and "## Methodology" not in shown

    flow.turn(task, "chat")
    flow.ask(task, "say more about the second part")

    answer = content_text(flow.model.newest()[-2].content)
    assert answer.startswith(shown)
    assert report["content"].strip() in answer
    # Only the model reads it there: the chat is stored and shown as it was.
    assert flow.chat(task)[1][1] == shown
    with flow.open(task) as ws:
        assert _until(ws, "ready")["payload"]["history"][1]["content"] == shown
    assert _reports(flow, task)[0]["id"] == report["id"]


@pytest.mark.asyncio
async def test_a_report_too_large_for_the_model_is_cut_and_not_the_summary(tmp_path):
    store = SessionStore(tmp_path / "s.db")
    task = await store.create_session("chat")
    await store.create_run(task, "r1", "t1")
    await store.append_many(
        task,
        [
            ChatMessage(role="user", content="Q"),
            ChatMessage(role="assistant", content="The summary."),
        ],
        run_id="r1",
    )
    await store.upsert_artifact(
        "a1", task, run_id="r1", kind="report", title="R", content="x" * 50_000
    )
    path = await store.path(task)

    read = await ws_module._model_messages(store, task, path, mode="chat", window=8_192)
    answer = content_text(read[1].content)
    assert answer.startswith("The summary.\n\nThe whole report")
    assert answer.endswith("[The rest is in the report panel.]")
    assert len(answer) < 7_000
    assert content_text(path[1].message.content) == "The summary."
    # Research writes from its evidence, and is not given the report.
    plain = await ws_module._model_messages(
        store, task, path, mode="research", window=8_192
    )
    assert [content_text(message.content) for message in plain] == ["Q", "The summary."]


@pytest.mark.parametrize(
    ("first", "second"), [("chat", "research"), ("research", "chat")]
)
def test_a_message_is_asked_again_in_the_other_kind(flow, first, second):
    task = flow.task(first)
    question = "When was the Kerr metric discovered and by whom?"
    flow.ask(task, question)
    flow.turn(task, second)
    flow.ask(task, question, branch_from=0)

    path = flow.path(task)
    assert [entry.message.role for entry in path] == ["user", "assistant"]
    assert (path[0].branch_count, path[0].branch_index) == (2, 1)
    researched = "## Sources" in content_text(path[1].message.content)
    assert researched is (second == "research")

    # The other version is still there, and is read as it was.
    with flow.open(task) as ws:
        _until(ws, "ready")
        ws.send_json({"type": "select_branch", "seq": path[0].sibling_seqs[0]})
        shown = _until(ws, "history_replaced", "error")["payload"]["history"]
    assert ("## Sources" in shown[1]["content"]) is (first == "research")


# ---- a run that was interrupted ---------------------------------------------------


def _stop_while_writing(flow: _App, task: str, question: str) -> str:
    """A research run stopped as its answer is begun; its id."""

    async def stop() -> None:
        assert cancel_session_run(task)
        await asyncio.sleep(5)

    flow.model.on_write = stop
    with flow.open(task) as ws:
        _until(ws, "ready")
        ws.send_json({"type": "prompt", "text": question, "web_search": "auto"})
        ended = _to_the_end(ws)[-1]
    flow.model.on_write = None
    assert ended["payload"]["status"] == "cancelled"
    return ended["run_id"]


def test_an_interrupted_run_waits_through_the_turns_in_between(flow):
    task = flow.task("research")
    question = "When was the Kerr metric discovered and by whom?"
    run = _stop_while_writing(flow, task, question)

    flow.turn(task, "chat")
    with flow.open(task) as ws:
        assert _until(ws, "ready")["payload"]["research"]["resumable"] is None
        _ask(ws, "something else meanwhile")
    assert [message.role for message in flow.model.newest()[1:]] == [
        "user",
        "assistant",
        "user",
    ]

    flow.turn(task, "research")
    with flow.open(task) as ws:
        offered = _until(ws, "ready")["payload"]["research"]["resumable"]
        assert (offered["run_id"], offered["question"]) == (run, question)
        ws.send_json({"type": "research_control", "action": "resume", "run_id": run})
        events = _to_the_end(ws)

    # Its answer would have stood under the message in between.
    assert [e["payload"]["text"] for e in events if e["type"] == "prompt_started"] == [
        question
    ]
    chat = flow.chat(task)
    assert [role for role, _ in chat] == ["user", "assistant"] * 3
    assert chat[2][1] == "something else meanwhile"
    assert chat[4][1] == question and "## Sources" in chat[5][1]
    with flow.open(task) as ws:
        assert _until(ws, "ready")["payload"]["research"]["resumable"] is None


def test_two_windows_do_not_both_go_on_with_one_run(flow):
    task = flow.task("research")
    run = _stop_while_writing(flow, task, "When was the Kerr metric discovered?")
    resume = {"type": "research_control", "action": "resume", "run_id": run}
    with flow.open(task) as first, flow.open(task) as second:
        for window in (first, second):
            offer = _until(window, "ready")["payload"]["research"]["resumable"]
            assert offer["run_id"] == run
        first.send_json(resume)
        _to_the_end(first)
        chat = flow.chat(task)
        flow.model.requests.clear()
        second.send_json(resume)
        refused = _until(second, "error")
    assert "already" in refused["payload"]["message"]
    assert not flow.model.requests
    assert flow.chat(task) == chat


def test_an_interrupted_run_goes_on_in_place_when_nothing_came_after_it(flow):
    task = flow.task("research")
    question = "When was the Kerr metric discovered and by whom?"
    run = _stop_while_writing(flow, task, question)
    flow.turn(task, "chat")
    flow.turn(task, "research")

    with flow.open(task) as ws:
        _until(ws, "ready")
        ws.send_json({"type": "research_control", "action": "resume", "run_id": run})
        events = _to_the_end(ws)

    assert not [event for event in events if event["type"] == "prompt_started"]
    assert [role for role, _ in flow.chat(task)] == ["user", "assistant", "assistant"]


def test_a_question_asked_again_brings_its_files(flow):
    task = flow.task("research")
    added = flow.client.post(
        "/api/v1/attachments",
        json={
            "filename": "kerr.txt",
            "media_type": "text/plain",
            "content_base64": "Um95IEtlcnIgZm91bmQgaXQgaW4gMTk2My4=",
            "session_id": task,
        },
    )
    assert added.status_code == 201, added.text
    file = added.json()["id"]
    store = flow.store
    asyncio.run(store.create_run(task, "old", "t", {"mode": "research"}))
    asyncio.run(
        store.save_research_run(
            "old",
            task,
            stage="research",
            state={"question": "Is it true?", "user_files": [file]},
        )
    )
    asyncio.run(store.finish_run("old", status="failed", outcome="error"))

    with flow.open(task) as ws:
        _until(ws, "ready")
        ws.send_json({"type": "research_control", "action": "resume", "run_id": "old"})
        _to_the_end(ws)

    shown = flow.client.get(f"/api/v1/sessions/{task}").json()["history"]
    assert shown[0]["content"] == "Is it true?"
    assert [item["id"] for item in shown[0]["attachments"]] == [file]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("ran_in", "now"), [("research", "chat"), ("chat", "research")]
)
async def test_a_cut_off_run_is_restored_by_the_kind_it_was(tmp_path, ran_in, now):
    # A resumed research run does not say its question again; a normal run without
    # one has nothing to stand under.
    store = SessionStore(tmp_path / "s.db")
    task = await store.create_session(ran_in)
    await store.create_run(task, "r0", "t0", {"mode": ran_in})
    await store.append_many(
        task,
        [
            ChatMessage(role="user", content="Q"),
            ChatMessage(role="assistant", content="Stopped.", incomplete=True),
        ],
        run_id="r0",
    )
    await store.finish_run("r0", status="cancelled", outcome="cancelled")
    await store.create_run(task, "r1", "t1", {"mode": ran_in})
    for sequence, (kind, payload) in enumerate(
        [("run_state", {"state": "calling_model"}), ("message_delta", {"delta": "It"})]
    ):
        await store.append_run_event(
            "r1", sequence, kind, {"type": kind, "payload": payload}, 1.0
        )
    await store.update_session(task, mode=now)

    await store.interrupt_incomplete_runs()

    kept = [message.error_code for message in await store.messages(task)]
    assert kept == ([None, None, CUT_OFF_CODE] if ran_in == "research" else [None] * 2)


# ---- what is counted, and where ---------------------------------------------------


def _counted(flow: _App) -> dict[str, int]:
    summary = flow.client.get("/api/v1/usage/summary?period=all").json()
    return {
        item["mode"]: item["calls"] + other["calls"]
        for item, other in zip(
            summary["local"]["modes"], summary["api"]["modes"], strict=True
        )
    }


@pytest.mark.parametrize("private", [False, True])
def test_a_run_is_counted_under_the_kind_it_was(flow, private):
    if private:
        flow.private()
    task = flow.task()
    flow.ask(task, "hello there")
    assert _counted(flow) == {"chat": 1, "coding": 0, "research": 0}

    flow.turn(task, "research")
    assert _counted(flow) == {"chat": 1, "coding": 0, "research": 0}
    flow.ask(task, "When was the Kerr metric discovered and by whom?")
    researched = _counted(flow)["research"]
    assert researched > 1

    flow.turn(task, "chat")
    flow.ask(task, "thanks")
    flow.turn(task, "research")
    assert _counted(flow) == {"chat": 2, "coding": 0, "research": researched}


# ---- what was read stays read -----------------------------------------------------


async def _marked(store: SessionStore, task: str) -> Taint:
    taint = Taint()
    await ws_module._mark_what_was_read(taint, store, task)
    return taint


def test_a_task_that_researched_web_pages_has_read_them(flow):
    task = flow.task("research")
    flow.ask(task, "When was the Kerr metric discovered and by whom?")
    flow.turn(task, "chat")
    with flow.open(task) as ws:
        _until(ws, "ready")
        _grants, taint = ws_module._TASK_ACCESS[task]
        assert taint.tainted and not taint.private
        assert taint.describe() == "This chat has read text from a web page."

    # Exported and imported, it has no sources stored, and quotes them still.
    exported = flow.client.get(f"/api/v1/sessions/{task}/export?format=json").json()
    exported["session"]["mode"] = "chat"
    made = flow.client.post("/api/v1/sessions/import", json={"document": exported})
    assert made.status_code == 201, made.text
    again = made.json()["id"]
    assert asyncio.run(flow.store.research_sources(again)) == []
    assert asyncio.run(_marked(flow.store, again)).tainted


def test_a_run_that_was_stopped_has_read_what_it_wrote_from(flow):
    task = flow.task("research")
    flow.model.begun = "It was found in 1963 [E1]. "
    _stop_while_writing(flow, task, "When was the Kerr metric discovered and by whom?")
    assert asyncio.run(flow.store.research_sources(task)) == []
    assert "Research stopped here" in flow.chat(task)[-1][1]
    assert asyncio.run(_marked(flow.store, task)).tainted


@pytest.mark.asyncio
async def test_what_research_did_not_read_from_the_web_marks_nothing(tmp_path):
    store = SessionStore(tmp_path / "s.db")
    task = await store.create_session("research")
    # The user's own file is theirs, as it is without Research.
    await store.upsert_research_source(
        "s1", task, url="attachment:f1", title="mine.txt", status="fetched"
    )
    await store.append_many(
        task,
        [
            ChatMessage(role="user", content="Q"),
            ChatMessage(
                role="assistant",
                content="So it says [1].\n\n## Sources\n\n[1] mine.txt — your file.\n",
            ),
            ChatMessage(role="assistant", content="Not verified, from what I know."),
        ],
    )
    assert not (await _marked(store, task)).tainted

    # Every version counts, not only the one on screen.
    await store.append_many(
        task,
        [
            ChatMessage(role="user", content="Q2"),
            ChatMessage(
                role="assistant",
                content=f"## Sources\n\n[1] A — b — org. <{WIKI}>\n",
            ),
        ],
    )
    await store.begin_branch(task, 0)
    assert await store.path(task) == []
    assert (await _marked(store, task)).tainted


def test_a_window_left_open_learns_what_another_one_researched(flow):
    task = flow.task()
    with flow.open(task) as old:
        _until(old, "ready")
        _ask(old, "hello there")
        _grants, taint = ws_module._TASK_ACCESS[task]
        assert not taint.tainted
        flow.turn(task, "research")
        flow.ask(task, "When was the Kerr metric discovered and by whom?")
        flow.turn(task, "chat")

        _ask(old, "and now?")

        assert taint.tainted
        assert "discovered by Roy Kerr in 1963" in flow.model.read()


@pytest.mark.parametrize(
    ("answer", "lists"),
    [
        ("Text [1].\n\n## Sources\n\n[1] T — h · news. <https://a.example/x>\n", True),
        ("## Sources\n\n[1] T — your file.\n", False),
        ("See [1] T — h. <https://a.example/x>", False),
        ("## Sources\n\nThe Nile, the Rhine.", False),
        ("", False),
    ],
)
def test_the_sources_of_an_answer_are_recognised(answer, lists):
    assert lists_pages(answer) is lists


# ---- history off ------------------------------------------------------------------


def test_with_history_off_the_change_stores_nothing_more(flow):
    flow.private()
    task = flow.task()
    secret = "When was the Kerr metric discovered, asks SECRETWORD?"
    flow.ask(task, secret)
    flow.turn(task, "research")
    flow.ask(task, secret)
    flow.turn(task, "chat")
    with flow.open(task) as ws:
        ready = _until(ws, "ready")["payload"]
        assert ready["history"] == []

    assert flow.chat(task) == [] and _reports(flow, task) == []
    db = sqlite3.connect(config_module.config.db_path)
    try:
        tables = [
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        kept = {
            table: json.dumps(
                db.execute(f'SELECT * FROM "{table}"').fetchall(), default=str
            )
            for table in tables
        }
    finally:
        db.close()
    assert not [name for name, rows in kept.items() if "SECRETWORD" in rows]
    assert not [name for name, rows in kept.items() if "Roy Kerr" in rows]
    runs = asyncio.run(flow.store.runs(task, 10))
    assert len(runs) == 2 and all(run.snapshot is None for run in runs)
