"""Runs as people really use them: several tasks at once, switching between them.

A run belongs to the backend, so leaving a task and coming back attaches a new
socket to work an older one started. Each test here pins something that broke
only in that second window, or only while the first one was away.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import sqlite3
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import run_registry, services
from app import ws as ws_module
from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, CompletionResult, StreamDone
from app.main import app
from app.memory.db import SessionStore
from app.settings import MemorySecretStore
from app.tools.base import (
    ApprovalDecision,
    ApprovalRequest,
    Tool,
    ToolContext,
    ToolResult,
)
from app.tools.registry import ToolRegistry
from app.usage import ModelCallRecord
from app.ws import _BACKGROUND_TASKS, _Connection, _guarded_resume

WAIT_S = 8.0


class _AskTool(Tool):
    """Asks the user, and remembers the answer it was given."""

    name = "ask_user"
    description = "Ask."
    parameters = {"type": "object", "properties": {}}  # noqa: RUF012

    def __init__(self, answers: list[ApprovalDecision], model: _Model) -> None:
        self._answers = answers
        self._model = model

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        answer = await ctx.approve(
            ApprovalRequest(
                kind="filesystem_read",
                summary="Let Flow read files in Reports",
                offers=("read_task", "read_always"),
            )
        )
        self._answers.append(answer)
        # A step that takes its time and prints nothing, as many commands do.
        while self._model.working:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        return ToolResult.success("asked")


class _Model:
    """Answers by what the newest message says; ``hold`` waits to be let go."""

    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []
        self.released = False
        self.holding = False
        self.titles_wait = False
        self.working = False
        self.title_error: str | None = None
        self.closed = False

    async def aclose(self) -> None:
        self.closed = True

    async def stream(self, request: CompletionRequest):
        system = content_text(request.messages[0].content)
        if system.startswith("Write a title"):
            # Let go from the test's own thread, so an asyncio.Event cannot.
            while self.titles_wait:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
            if self.closed:
                self.title_error = "the client was closed"
                raise RuntimeError(self.title_error)
            yield _done(ChatMessage(role="assistant", content="A better title"))
            return
        self.requests.append(request)
        newest = request.messages[-1]
        said = content_text(newest.content)
        if newest.role == "user" and said.startswith("ask"):
            yield _done(
                ChatMessage(
                    role="assistant",
                    content=None,
                    tool_calls=[ToolCall(id="c1", name="ask_user", arguments="{}")],
                ),
                "tool_calls",
            )
            return
        if newest.role == "user" and said.startswith("hold"):
            self.holding = True
            while not self.released:  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        yield _done(ChatMessage(role="assistant", content=f"answered {said[:40]}"))


def _done(message: ChatMessage, reason: Any = "end_turn") -> StreamDone:
    return StreamDone(CompletionResult(message=message, stop_reason=reason))


class _Bench:
    """One app, one chat task, a scripted model, and as many windows as wanted."""

    def __init__(self, client: TestClient, session_id: str, model: _Model) -> None:
        self.client = client
        self.session_id = session_id
        self.model = model
        self.answers: list[ApprovalDecision] = []

    def window(self, session_id: str | None = None):
        return self.client.websocket_connect(
            f"/api/v2/ws?session_id={session_id or self.session_id}"
        )

    def until(self, condition: Callable[[], bool], what: str) -> None:
        deadline = time.monotonic() + WAIT_S
        while not condition():
            assert time.monotonic() < deadline, f"timed out waiting for {what}"
            time.sleep(0.01)

    def run_status(self) -> str:
        return self.client.get("/api/v1/runs").json()["runs"][0]["status"]


def _next(ws) -> dict[str, Any]:
    """The next frame, or a failure instead of a hang."""

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(ws.receive_json).result(timeout=WAIT_S)
    finally:
        pool.shutdown(wait=False)


def _frames_until(ws, *types: str) -> list[dict[str, Any]]:
    frames: list[dict[str, Any]] = []
    while not frames or frames[-1]["type"] not in types:
        frames.append(_next(ws))
    return frames


@pytest.fixture
def bench(tmp_path, monkeypatch) -> Iterator[_Bench]:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "bench-token")
    services.reset_services()
    model = _Model()

    async def no_apps(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(ws_module, "_work_apps", no_apps)
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: model)
    with TestClient(app, headers={"Authorization": "Bearer bench-token"}) as client:
        created = client.post(
            "/api/v1/providers",
            json={
                "id": "local",
                "name": "Ollama",
                "kind": "ollama",
                "model": "scripted",
                "capabilities": {"tool_calling": True},
            },
        )
        assert created.status_code == 201, created.text
        settings = client.get("/api/v1/settings").json()
        settings["selected_provider_id"] = "local"
        settings["onboarding_completed"] = True
        assert client.put("/api/v1/settings", json=settings).status_code == 200
        session = client.post("/api/v1/sessions", json={"mode": "chat"})
        assert session.status_code == 201, session.text
        made = _Bench(client, session.json()["id"], model)

        def build(
            _mode: str,
            _workspace: str | None,
            _approval: str,
            approve: Any,
            _demo: bool = False,
            history: list[ChatMessage] | None = None,
            *_args: object,
            **_kwargs: object,
        ) -> AgentLoop:
            registry = ToolRegistry(ToolContext(approve=approve))
            registry.register(_AskTool(made.answers, model))
            return AgentLoop(
                llm=model, tools=registry, system_prompt="You.", initial_history=history
            )

        monkeypatch.setattr(ws_module, "_build_for_mode", build)
        try:
            yield made
        finally:
            model.released = True
            model.titles_wait = False
            model.working = False
    services.reset_services()


def _approval(ws) -> dict[str, Any]:
    return _frames_until(ws, "approval_required")[-1]["payload"]


# ---- approvals ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "grant", "take_over"),
    [
        ({"approved": True, "grant": "read_always"}, "read_always", False),
        ({"approved": False, "take_over": True}, None, True),
    ],
)
def test_the_answer_reaches_the_tool_whole(bench, answer, grant, take_over):
    # Every answer goes through the run registry, which carried six of its eight
    # parts: "Allow for this task", "Always allow" and "Take over" were dropped,
    # so a shared folder was asked about again at the next file.
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "ask me"})
        asked = _approval(ws)
        ws.send_json({"type": "approval", "id": asked["id"], **answer})
        _frames_until(ws, "run_completed")

    assert len(bench.answers) == 1
    assert bench.answers[0].grant == grant
    assert bench.answers[0].take_over is take_over


def test_a_run_waiting_for_you_says_so_to_every_list(bench):
    # The sidebar's "Needs you", the Task Center and the notification all read
    # the run's row, and nothing ever wrote that state there.
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "ask me"})
        asked = _approval(ws)
        bench.until(
            lambda: bench.run_status() == "awaiting_approval", "awaiting_approval"
        )
        ws.send_json({"type": "approval", "id": asked["id"], "approved": True})
        frames = _frames_until(ws, "run_completed")

    states = [f["payload"]["state"] for f in frames if f["type"] == "run_state"]
    assert states[0] == "running_tool", "once answered, it is working again"
    assert bench.run_status() == "completed"


def test_coming_back_while_the_approved_step_runs_does_not_ask_again(bench):
    # A window that comes back replays the run from its start. Nothing after the
    # question said it was answered until the step itself had something to say.
    bench.model.working = True
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "ask me"})
        asked = _approval(ws)
        ws.send_json({"type": "approval", "id": asked["id"], "approved": True})
        bench.until(lambda: len(bench.answers) == 1, "the step to start")
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        frames = _frames_until(ws, "approval_resolved")
        assert frames[-1]["payload"] == {"id": asked["id"]}
        assert [f["payload"]["id"] for f in frames if f["type"] == "approval_required"]
        assert bench.run_status() == "executing", "and the step is still going"
        bench.model.working = False
        _frames_until(ws, "run_completed")


def _told(events: list[dict[str, Any]], kind: str) -> list[str]:
    return [e["payload"]["id"] for e in events if e["type"] == kind]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["approved", "denied", "expired", "stopped"])
async def test_every_ending_of_a_question_is_kept(tmp_path, how):
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")
    sent: list[dict[str, Any]] = []

    class _Socket:
        async def send_json(self, value: dict[str, Any]) -> None:
            sent.append(value)

    connection = _Connection(
        _Socket(),
        AgentLoop(
            llm=_Model(), tools=ToolRegistry(ToolContext()), system_prompt="You."
        ),
        store=store,
        session_id=session_id,
        mode="chat",
        audit_enabled=False,
    )
    run_id = connection.reserve_run_identity()
    await store.create_run(session_id, run_id, "turn", {})
    connection._run_recorded = True
    waiting = asyncio.create_task(
        connection.approve(
            ApprovalRequest(
                kind="command",
                summary="Run it",
                timeout_seconds=0.05 if how == "expired" else 30.0,
            )
        )
    )
    while not _told(sent, "approval_required"):  # noqa: ASYNC110
        await asyncio.sleep(0.005)
    [asked] = _told(sent, "approval_required")
    if how == "stopped":
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
    else:
        if how != "expired":
            connection.resolve_approval(asked, how == "approved")
        assert (await waiting).approved is (how == "approved")

    kept = [event.payload for event in await store.run_events(run_id)]
    assert _told(kept, "approval_resolved") == [asked]
    order = [event["type"] for event in kept]
    assert order.index("approval_required") < order.index("approval_resolved")


def test_an_answered_question_is_not_asked_again_after_a_reload(bench):
    # The state around the question says the same, for the task lists.
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "ask me, then stay"})
        asked = _approval(ws)
        ws.send_json({"type": "approval", "id": asked["id"], "approved": True})
        _frames_until(ws, "run_completed")
    run = bench.client.get("/api/v1/runs").json()["runs"][0]
    events = bench.client.get(f"/api/v1/runs/{run['id']}/events").json()["events"]
    kinds = [
        (item["type"], item["frame"]["payload"].get("state"))
        for item in events
        if item["type"] in {"approval_required", "run_state"}
    ]
    at = kinds.index(("approval_required", None))
    assert kinds[at - 1] == ("run_state", "awaiting_approval")
    assert kinds[at + 1] == ("run_state", "running_tool")


# ---- coming back to a run ----------------------------------------------------


def _start_and_leave(bench: _Bench, text: str = "hold on") -> None:
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": text})
        bench.until(lambda: bench.model.holding, "the run to start")


def test_a_message_typed_after_coming_back_steers_the_run(bench):
    # Only the socket that started a run could steer it. After switching to
    # another task and back, the message was refused as "already running".
    _start_and_leave(bench)
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "use metric units"})
        frames = _frames_until(ws, "steer_accepted", "error")
        assert frames[-1]["type"] == "steer_accepted", frames[-1]["payload"]
        bench.model.released = True
        _frames_until(ws, "run_completed")

    said = [content_text(r.messages[-1].content) for r in bench.model.requests]
    assert said == ["hold on", "use metric units"]


def test_the_next_message_is_taken_as_soon_as_the_run_ends(bench, monkeypatch):
    # The window sends its queued follow-up the moment it sees the run end. The
    # run it came back to was still being tidied away, so it was refused.
    async def slowly(self) -> None:
        await asyncio.sleep(0.6)

    monkeypatch.setattr(AgentLoop, "stop_background_commands", slowly)
    _start_and_leave(bench)
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        bench.model.released = True
        _frames_until(ws, "run_completed")
        ws.send_json({"type": "prompt", "text": "and now this"})
        frames = _frames_until(ws, "prompt_started", "error")
        assert frames[-1]["type"] == "prompt_started", frames[-1]["payload"]
        _frames_until(ws, "run_completed")


def test_leaving_right_after_the_first_answer_still_names_the_task(bench):
    # The title is asked for after the answer; leaving closed the model's
    # client under that request, so the task kept its first line as its name.
    bench.model.titles_wait = True
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "what is a monad"})
        _frames_until(ws, "run_completed")
    time.sleep(0.2)
    bench.model.titles_wait = False

    def title() -> str:
        return bench.client.get(f"/api/v1/sessions/{bench.session_id}").json()["title"]

    bench.until(lambda: title() == "A better title", "the model's title")
    assert bench.model.title_error is None
    bench.until(lambda: bench.model.closed, "the client to be closed afterwards")


# ---- two windows on one task ---------------------------------------------------


def test_a_second_window_joins_the_run_the_first_one_started(bench):
    # The first window had finished a run of its own. It then waited for the
    # other window's run to end before reading anything more -- Stop included.
    with bench.window() as first:
        assert _next(first)["type"] == "ready"
        first.send_json({"type": "prompt", "text": "hello"})
        _frames_until(first, "run_completed")
        with bench.window() as second:
            assert _next(second)["type"] == "ready"
            second.send_json({"type": "prompt", "text": "hold on"})
            bench.until(lambda: bench.model.holding, "the second window's run")

            first.send_json({"type": "prompt", "text": "from the first window"})
            frames = _frames_until(first, "steer_accepted", "error")
            assert frames[-1]["type"] == "steer_accepted", frames[-1]["payload"]
            bench.model.released = True
            _frames_until(first, "run_completed")
            _frames_until(second, "run_completed")


def test_a_window_reads_what_another_one_added_before_it_goes_on(bench):
    with bench.window() as first, bench.window() as second:
        assert _next(first)["type"] == "ready"
        assert _next(second)["type"] == "ready"
        second.send_json({"type": "prompt", "text": "said in the second window"})
        _frames_until(second, "run_completed")
        first.send_json({"type": "prompt", "text": "said in the first window"})
        _frames_until(first, "run_completed")

    newest = [content_text(m.content) for m in bench.model.requests[-1].messages]
    assert "said in the second window" in newest, newest


# ---- a prompt that never starts ------------------------------------------------


def _leaf(bench: _Bench) -> list[str]:
    history = bench.client.get(f"/api/v1/sessions/{bench.session_id}").json()["history"]
    return [m["content"] for m in history if m["role"] == "user"]


def test_an_edit_that_cannot_be_sent_leaves_the_task_as_it_was(bench):
    # The branch was moved before the files were checked, so an edit whose file
    # was gone failed *and* cut the task back to before that message.
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        for text in ("one", "two"):
            ws.send_json({"type": "prompt", "text": text})
            _frames_until(ws, "run_completed")
        ws.send_json(
            {
                "type": "prompt",
                "text": "one, changed",
                "branch_from": 0,
                "attachments": ["not-there"],
            }
        )
        refused = _frames_until(ws, "error")[-1]["payload"]
        assert refused["retryable"] is False, "nothing runs, so the window must say so"
    assert _leaf(bench) == ["one", "two"]


@pytest.mark.asyncio
async def test_a_research_resume_that_breaks_ends_its_run(tmp_path):
    # The window shows a resumed run as busy at once. A failure said so in an
    # error, but nothing ended the run: it stayed busy, and its row active.
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("research")
    sent: list[dict[str, Any]] = []

    class _Socket:
        async def send_json(self, value: dict[str, Any]) -> None:
            sent.append(value)

    class _Broken:
        async def run_turn(self, *_args: object, **_kwargs: object):
            raise RuntimeError("the engine broke")
            yield

        last_report = None

    registry = ToolRegistry(ToolContext())
    model = _Model()
    connection = _Connection(
        _Socket(),
        AgentLoop(llm=model, tools=registry, system_prompt="You."),
        store=store,
        session_id=session_id,
        mode="research",
        audit_enabled=False,
    )
    connection._research_pipeline = _Broken()
    await store.create_run(session_id, "old", "t", {}, retain_history=True)
    await store.save_research_run(
        "old", session_id, stage="research", state={"question": "Why?"}
    )
    await store.finish_run("old", status="failed", outcome="error")
    connection.reserve_run_identity()
    connection.detach()
    await _guarded_resume(connection, "old")
    await asyncio.gather(*_BACKGROUND_TASKS, return_exceptions=True)

    run = (await store.runs(session_id, 1))[0]
    assert run.id != "old"
    assert run.status == "failed" and run.completed_at is not None
    assert await store.has_run_event(run.id, "run_completed")
    assert model.closed, "a run left behind closes its own connection"


# ---- a busy database, a busy model ---------------------------------------------


def test_a_locked_database_does_not_fail_the_answer(bench, monkeypatch):
    # Remembering the shortened context is bookkeeping after the fact (B-075).
    from app.agent.events import ContextSummaryEvent, TurnEndEvent

    async def turn(self, text, *, cancel=None, max_turns=None):
        del cancel, max_turns
        self.history.append(ChatMessage(role="user", content=text))
        yield ContextSummaryEvent(summary="short", source="fallback")
        self.history.append(ChatMessage(role="assistant", content="fine"))
        yield TurnEndEvent()

    async def locked(self, session_id, **fields):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(AgentLoop, "run_turn", turn)
    monkeypatch.setattr(SessionStore, "update_session", locked)
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        ws.send_json({"type": "prompt", "text": "hello"})
        ended = _frames_until(ws, "run_completed")[-1]
    assert ended["payload"]["status"] == "completed", ended["payload"]


@pytest.mark.asyncio
async def test_opening_a_task_does_not_disturb_a_run_on_the_same_computer(monkeypatch):
    # Preparing reads a task into the local model's one prompt cache. Opening
    # another task while one worked threw the working one's cache away.
    monkeypatch.setattr(ws_module, "PREPARE_DELAY_S", 0.0)
    loads: list[str] = []

    class _Service:
        async def ensure_model(self, _profile: object, *, reason: str) -> bool:
            loads.append(reason)
            return False

    connection = object.__new__(_Connection)
    connection._active_task = None
    local = ws_module._LocalModel(
        profile=None, service=_Service(), client=None, prepare=True
    )
    release = asyncio.Event()
    other = asyncio.create_task(release.wait())
    run_registry.register_session_run("another-task", other)
    preparing = asyncio.create_task(connection._prepare(local))
    await asyncio.sleep(0.05)
    assert loads == []
    release.set()
    await other
    await asyncio.wait_for(preparing, WAIT_S)
    assert loads == ["prepare"]


@pytest.mark.asyncio
async def test_closing_flow_ends_the_wait_for_another_task(monkeypatch):
    # The stream of what is running ends first when Flow closes. Waiting on an
    # ended one returns at once, so this went round without ever letting go of
    # the event loop, and nothing else could be shut down.
    monkeypatch.setattr(ws_module, "PREPARE_DELAY_S", 0.0)
    rounds = 0

    class _Ended:
        closed = True
        latest = SimpleNamespace(runs=("another-task",))

        async def next(self, timeout_s: float | None = None) -> None:
            nonlocal rounds
            rounds += 1
            assert rounds < 100, "it never stops asking"

    monkeypatch.setattr(ws_module, "subscribe_activity", _Ended)
    monkeypatch.setattr(ws_module, "unsubscribe_activity", lambda _activity: None)
    connection = object.__new__(_Connection)
    connection._active_task = None
    local = ws_module._LocalModel(profile=None, service=None, client=None, prepare=True)
    await asyncio.wait_for(connection._prepare(local), WAIT_S)


# ---- stopping, and closing Flow --------------------------------------------------


@pytest.mark.asyncio
async def test_stop_does_not_wait_for_a_model_to_load(tmp_path):
    # Stop was looked at only once the model was in memory: a minute for a
    # large one, with the button pressed and nothing happening.
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")

    class _Socket:
        async def send_json(self, value: dict[str, Any]) -> None:
            del value

    loading = asyncio.Event()

    class _Service:
        async def ensure_model(self, *_args: object, **_kwargs: object) -> bool:
            loading.set()
            await asyncio.Event().wait()
            return True

    model = _Model()
    connection = _Connection(
        _Socket(),
        AgentLoop(llm=model, tools=ToolRegistry(ToolContext()), system_prompt="You."),
        store=store,
        session_id=session_id,
        mode="chat",
        audit_enabled=False,
    )
    connection.configure_local_model(None, _Service(), None, prepare=False)
    run = asyncio.create_task(connection.run_prompt("hello"))
    await loading.wait()
    connection.stop()
    await asyncio.wait_for(run, WAIT_S)

    assert (await store.runs(session_id, 1))[0].status == "cancelled"
    assert model.requests == [], "and the model is never asked"


@pytest.mark.asyncio
async def test_closing_flow_waits_for_what_a_left_run_started():
    # Its commands are stopped here; left to itself, one outlived the app.
    finished: list[str] = []

    async def stop_the_commands() -> object:
        await asyncio.sleep(0.05)
        finished.append("stopped")
        return None

    run_registry.keep_until_closed(asyncio.create_task(stop_the_commands()))
    await run_registry.shutdown_session_runs(grace_seconds=2.0)
    assert finished == ["stopped"]


def test_a_restore_in_the_folder_is_named_and_moves_nothing(bench, tmp_path):
    # Said as "already has an active run", which never ends for the window --
    # and an edited message had already cut the session back by then.
    folder = tmp_path / "project"
    folder.mkdir()
    created = bench.client.post(
        "/api/v1/workspaces", json={"name": "Project", "path": str(folder)}
    )
    assert created.status_code == 201, created.text
    coding = bench.client.post(
        "/api/v1/sessions",
        json={"mode": "coding", "workspace_id": created.json()["id"]},
    )
    assert coding.status_code == 201, coding.text
    bench.session_id = coding.json()["id"]
    with bench.window() as ws:
        assert _next(ws)["type"] == "ready"
        for text in ("one", "two"):
            ws.send_json({"type": "prompt", "text": text})
            _frames_until(ws, "run_completed")
        key = run_registry.begin_workspace_mutation(folder)
        assert key is not None
        try:
            ws.send_json({"type": "prompt", "text": "one, changed", "branch_from": 0})
            refused = _frames_until(ws, "error")[-1]["payload"]
        finally:
            run_registry.end_workspace_mutation(key)
        assert refused["code"] == "workspace_busy", refused
        assert "being restored" in refused["message"]
    assert _leaf(bench) == ["one", "two"]


@pytest.mark.asyncio
async def test_a_title_written_during_the_next_message_is_still_counted(tmp_path):
    # It was booked to whichever run was current by then: one with no row yet
    # (so the call was lost), or the next answer's.
    store = SessionStore(tmp_path / "s.db")
    session_id = await store.create_session("chat")

    class _Socket:
        async def send_json(self, value: dict[str, Any]) -> None:
            del value

    connection = _Connection(
        _Socket(),
        AgentLoop(
            llm=_Model(), tools=ToolRegistry(ToolContext()), system_prompt="You."
        ),
        store=store,
        session_id=session_id,
        mode="chat",
        audit_enabled=False,
    )
    named = connection.reserve_run_identity()
    await store.create_run(session_id, named, "turn", {})
    connection._title_run_id = named
    connection.reserve_run_identity()

    await connection.record_model_call(
        ModelCallRecord(
            id="call",
            model="scripted",
            purpose="title",
            started_at=1.0,
            duration_ms=5,
            outcome="completed",
        )
    )

    assert (await store.usage_report(run_id=named)).totals.calls == 1
    assert connection._model_calls == [], "and not in the next answer's total"
