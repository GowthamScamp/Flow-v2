"""How a run ends: what is kept, what is said, and what is not said twice.

Each test pins one way an ending went wrong: an answer lost because Flow was
closed while Git was slow, a run called failed although it answered, a message
typed at the last moment that nobody read, a Stop that came a moment too early.
"""

from __future__ import annotations

import asyncio
import json
import sqlite3
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket

from app import run_registry
from app.agent.budget import Budget
from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.checkpoints import FileChange, RollbackResult, TurnCheckpoints
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StopReason,
    StreamDone,
    StreamTextDelta,
)
from app.memory.db import SessionStore
from app.memory.recovery import CUT_OFF_TEXT
from app.research.pipeline import ResearchPipeline
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry
from app.ws import _Connection, _report_title, _restored_research

WAIT_S = 5.0


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send_json(self, value: dict[str, Any]) -> None:
        self.events.append(value)

    def told(self, kind: str) -> list[dict[str, Any]]:
        return [event["payload"] for event in self.events if event["type"] == kind]


class _Touch(Tool):
    """A step that says it is about to change a file."""

    name = "touch"
    description = "Touch."
    parameters = {"type": "object", "properties": {}}  # noqa: RUF012

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args
        if ctx.before_change is not None:
            await ctx.before_change(None)
        return ToolResult.success("touched")


def _done(message: ChatMessage, reason: StopReason = "end_turn") -> StreamDone:
    return StreamDone(CompletionResult(message=message, stop_reason=reason))


def _says(text: str) -> StreamDone:
    return _done(ChatMessage(role="assistant", content=text))


def _calls(name: str) -> StreamDone:
    call = ToolCall(id=f"call-{name}", name=name, arguments="{}")
    return _done(
        ChatMessage(role="assistant", content=None, tool_calls=[call]), "tool_calls"
    )


class _Model:
    """Gives its replies in order; one may be a function, run as it is asked."""

    def __init__(self, *replies: StreamDone | Callable[[], StreamDone]) -> None:
        self._replies = list(replies)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamDone]:
        self.requests.append(request)
        reply = self._replies.pop(0)
        yield reply if isinstance(reply, StreamDone) else reply()


def _start(connection: _Connection, text: str) -> asyncio.Task[None]:
    """A run the way the receive loop starts one, so that closing Flow finds it."""

    run_id = connection.reserve_run_identity()
    task = asyncio.create_task(connection.run_prompt(text))
    assert connection.session_id is not None
    run_registry.register_session_run(
        connection.session_id, task, cancel=connection.stop, run_id=run_id
    )
    connection.attach_task(task)
    return task


async def _connection(
    tmp_path: Path, loop: AgentLoop, mode: str = "chat"
) -> tuple[_Connection, _Socket, SessionStore, str]:
    store = SessionStore(tmp_path / "runs.db")
    session_id = await store.create_session(mode)
    socket = _Socket()
    connection = _Connection(
        cast(WebSocket, socket),
        loop,
        store=store,
        session_id=session_id,
        persisted=len(loop.history),
        mode=mode,
        audit_enabled=False,
        run_snapshot={"mode": mode, "workspace": {"path": str(tmp_path)}},
    )
    return connection, socket, store, session_id


def _loop(model: _Model, *tools: Tool, max_turns: int = 25) -> AgentLoop:
    registry = ToolRegistry(ToolContext())
    for tool in tools:
        registry.register(tool)
    return AgentLoop(
        llm=model,
        tools=registry,
        system_prompt="You.",
        budget=Budget(max_turns=max_turns),
    )


# ---- S2: Flow is closed while the turn's snapshot is still being taken ---------


class _SlowGit(TurnCheckpoints):
    """The snapshot before the turn is quick; the one after it never ends."""

    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir)
        self.waiting = asyncio.Event()

    async def snapshot(self, workspace: str | Path, label: str) -> str:
        del workspace
        if label.startswith("after"):
            self.waiting.set()
            await asyncio.Event().wait()
        return "c" * 40

    async def changes(
        self, workspace: str | Path, before: str, after: str
    ) -> list[FileChange]:
        del workspace, before, after
        return []


@pytest.mark.asyncio
async def test_a_slow_snapshot_does_not_delay_saving_the_answer(tmp_path) -> None:
    git = _SlowGit(tmp_path)
    loop = _loop(_Model(_calls("touch"), _says("All done.")), _Touch())
    connection, _socket, store, session_id = await _connection(tmp_path, loop, "coding")
    connection.configure_checkpoints(git)

    run = _start(connection, "change it")
    await asyncio.wait_for(git.waiting.wait(), WAIT_S)
    kept = [message.content for message in await store.messages(session_id)]
    assert kept == ["change it", None, "touched", "All done."]

    await run_registry.shutdown_session_runs(0.05)

    # Finished work is not called interrupted: that offers to go on with it.
    messages = await store.messages(session_id)
    assert [message.content for message in messages] == kept
    assert not messages[-1].incomplete
    await SessionStore(tmp_path / "runs.db").interrupt_incomplete_runs()
    ended = (await store.runs(session_id, 1))[0]
    assert (ended.status, ended.outcome) == ("completed", "success")
    assert run.cancelled()


class _QuickGit(_SlowGit):
    async def snapshot(self, workspace: str | Path, label: str) -> str:
        del workspace
        return label[0] * 40

    async def changes(
        self, workspace: str | Path, before: str, after: str
    ) -> list[FileChange]:
        del workspace, before, after
        return [FileChange("a.py", 1, 0)]


@pytest.mark.asyncio
async def test_a_turn_that_changed_files_can_be_rolled_back_at_once(tmp_path) -> None:
    # The Changes tab offers it for the turns it knows, and learned of this one
    # only when the session was next opened.
    loop = _loop(_Model(_calls("touch"), _says("All done.")), _Touch())
    connection, socket, store, session_id = await _connection(tmp_path, loop, "coding")
    connection.configure_checkpoints(_QuickGit(tmp_path))
    await asyncio.wait_for(_start(connection, "change it"), WAIT_S)

    (told,) = socket.told("artifact_upserted")
    (report,) = socket.told("turn_report")
    (kept,) = await store.artifacts(session_id)
    assert told["id"] == kept.id == f"turn-{report['run_id']}"
    assert (told["kind"], told["metadata"]) == ("turn_checkpoint", kept.metadata)
    assert told["metadata"]["after_commit"] == "a" * 40


class _Stuck(_Touch):
    """A step that needs longer to stop than Flow waits when it closes."""

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args, ctx
        try:
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0.3)
        raise AssertionError("never reached")


@pytest.mark.asyncio
async def test_a_step_cut_off_by_closing_flow_is_answered(tmp_path) -> None:
    # Saved as it stood, the call had no answer. A model's service refuses such a
    # conversation, so nothing could be sent in that task any more.
    model = _Model(_calls("touch"))
    loop = _loop(model, _Stuck())
    connection, socket, store, session_id = await _connection(tmp_path, loop)
    _start(connection, "run it")
    async with asyncio.timeout(WAIT_S):
        while not socket.told("tool_started"):  # noqa: ASYNC110
            await asyncio.sleep(0.01)

    await run_registry.shutdown_session_runs(0.05)
    await SessionStore(tmp_path / "runs.db").interrupt_incomplete_runs()

    question, asked, answer, last = await store.messages(session_id)
    assert (question.role, question.content) == ("user", "run it")
    assert [call.id for call in asked.tool_calls] == ["call-touch"]
    assert (answer.role, answer.tool_call_id) == ("tool", "call-touch")
    assert "Flow closed" in str(answer.content)
    assert (last.role, last.content) == ("assistant", CUT_OFF_TEXT)
    assert last.incomplete
    assert (await store.runs(session_id, 1))[0].outcome == "interrupted"


@pytest.mark.asyncio
async def test_an_answer_that_could_not_be_saved_is_restored_at_the_next_start(
    tmp_path,
) -> None:
    class Streaming(_Model):
        async def stream(
            self, request: CompletionRequest
        ) -> AsyncIterator[StreamDone | StreamTextDelta]:
            self.requests.append(request)
            yield StreamTextDelta("A long answer.")
            yield _says("A long answer.")

    connection, _socket, _store, session_id = await _connection(
        tmp_path, _loop(Streaming())
    )
    store = _BusyStore(tmp_path / "runs.db")
    store.fail = 2
    connection._store = store
    _start(connection, "ask")
    await asyncio.wait_for(store.saving.wait(), WAIT_S)
    closing = asyncio.create_task(run_registry.shutdown_session_runs(0.05))
    await asyncio.sleep(0.2)
    store.release.set()
    await asyncio.wait_for(closing, WAIT_S)
    assert await store.messages(session_id) == []

    # A run called finished is not looked at again, and the answer was gone.
    await SessionStore(tmp_path / "runs.db").interrupt_incomplete_runs()

    assert [message.content for message in await store.messages(session_id)] == [
        "ask",
        "A long answer.",
    ]


class _BusyStore(SessionStore):
    """Another part of Flow holds the database while the answer is saved."""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.saving = asyncio.Event()
        self.release = asyncio.Event()
        self.fail = 0

    async def append_many(
        self,
        session_id: str,
        messages: list[ChatMessage],
        *,
        run_id: str | None = None,
    ) -> None:
        self.saving.set()
        await self.release.wait()
        if self.fail:
            self.fail -= 1
            raise sqlite3.OperationalError("database is locked")
        await super().append_many(session_id, messages, run_id=run_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("first_save_fails", [False, True])
async def test_closing_flow_during_the_save_stores_the_answer_once(
    tmp_path, first_save_fails: bool
) -> None:
    connection, _socket, _store, session_id = await _connection(
        tmp_path, _loop(_Model(_says("A long answer.")))
    )
    store = _BusyStore(tmp_path / "runs.db")
    store.fail = int(first_save_fails)
    connection._store = store
    _start(connection, "ask")
    await asyncio.wait_for(store.saving.wait(), WAIT_S)

    closing = asyncio.create_task(run_registry.shutdown_session_runs(0.05))
    await asyncio.sleep(0.2)
    store.release.set()
    await asyncio.wait_for(closing, WAIT_S)

    # Once, whole, and without a line about an error: the answer was finished.
    messages = await store.messages(session_id)
    assert [(m.content, m.incomplete) for m in messages] == [
        ("ask", False),
        ("A long answer.", False),
    ]
    assert (await store.runs(session_id, 1))[0].status == "completed"


def test_shutdown_leaves_time_to_save_before_the_desktop_gives_up() -> None:
    # desktop/electron/main.cjs ends the backend 15 seconds after asking it to
    # stop. Runs, the apps and the local model all have to be done by then.
    main = (
        Path(__file__).resolve().parents[2] / "desktop" / "electron" / "main.cjs"
    ).read_text(encoding="utf-8")
    line = next(
        item
        for item in main.splitlines()
        if item.startswith("const BACKEND_GRACEFUL_SHUTDOWN_MS")
    )
    allowed_s = int(line.split("=")[1].strip(" ;").replace("_", "")) / 1000

    assert allowed_s - run_registry.SHUTDOWN_GRACE_S >= 5


# ---- a message typed as a run fails or reaches its limit -----------------------


def _run_end(socket: _Socket) -> dict[str, Any]:
    ended = socket.told("run_completed")
    assert len(ended) == 1
    return ended[0]


@pytest.mark.asyncio
async def test_a_message_answered_after_a_failure_makes_the_run_a_success(
    tmp_path,
) -> None:
    connection: _Connection

    def fail() -> StreamDone:
        # The user types while the model call that fails is still out.
        assert connection.steer_agent("then just say hello")
        return StreamDone(
            CompletionResult(
                message=ChatMessage(role="assistant", content=None),
                stop_reason="error",
                error="the model went away",
                error_code="provider_connection_error",
            )
        )

    loop = _loop(_Model(fail, _says("Hello.")))
    connection, socket, store, session_id = await _connection(tmp_path, loop)

    await connection.run_prompt("do it")

    assert _run_end(socket)["status"] == "completed"
    assert _run_end(socket)["error"] is None
    assert (await store.runs(session_id, 1))[0].status == "completed"


@pytest.mark.asyncio
async def test_a_message_typed_in_the_last_allowed_step_is_answered(tmp_path) -> None:
    connection: _Connection

    def last_step() -> StreamDone:
        assert connection.steer_agent("and what is 2+2?")
        return _calls("touch")

    loop = _loop(_Model(last_step, _says("4.")), _Touch(), max_turns=1)
    connection, socket, _store, _session_id = await _connection(tmp_path, loop)

    await connection.run_prompt("do it")

    assert content_text(loop.history[-1].content) == "4."
    assert _run_end(socket)["status"] == "completed"


class _HandOver(_Touch):
    """A step the user takes over: it ends the turn without another model call."""

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        del args, ctx
        return ToolResult(ok=True, output="The user does this.", terminate=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("max_turns", [1, 5])
async def test_a_message_typed_before_the_user_takes_over_is_answered(
    tmp_path, max_turns: int
) -> None:
    connection: _Connection

    def handing_over() -> StreamDone:
        assert connection.steer_agent("and what is 2+2?")
        return _calls("touch")

    model = _Model(handing_over, _says("4."))
    loop = _loop(model, _HandOver(), max_turns=max_turns)
    connection, socket, _store, _session_id = await _connection(tmp_path, loop)

    await connection.run_prompt("do it")

    asked = [str(m.content) for m in loop.history if m.role == "user"]
    assert asked == ["do it", "and what is 2+2?"]
    assert content_text(loop.history[-1].content) == "4."
    assert _run_end(socket)["status"] == "completed"


@pytest.mark.asyncio
async def test_a_failed_run_is_reported_once(tmp_path) -> None:
    failed = StreamDone(
        CompletionResult(
            message=ChatMessage(role="assistant", content=None),
            stop_reason="error",
            error="the model went away",
            error_code="provider_connection_error",
        )
    )
    connection, socket, _store, _id = await _connection(tmp_path, _loop(_Model(failed)))

    await connection.run_prompt("do it")

    assert _run_end(socket)["status"] == "failed"
    assert len(socket.told("error")) == 1
    assert socket.told("notification") == [], "the error card already says it"


# ---- Stop in the moment before a run begins --------------------------------------


@pytest.mark.asyncio
async def test_a_stop_before_the_run_has_begun_still_stops_it(tmp_path) -> None:
    model = _Model(_says("Too late."))
    connection, socket, _store, _id = await _connection(tmp_path, _loop(model))

    # What the receive loop does: reserve, start the task, and read the next
    # message, which can be a Stop, before that task first runs.
    connection.reserve_run_identity()
    run = asyncio.create_task(connection.run_prompt("do it"))
    connection.stop()
    await asyncio.wait_for(run, WAIT_S)

    assert _run_end(socket)["status"] == "cancelled"
    assert model.requests == []


@pytest.mark.asyncio
async def test_that_stop_does_not_reach_the_next_run(tmp_path) -> None:
    connection, socket, _store, _id = await _connection(
        tmp_path, _loop(_Model(_says("Hello.")))
    )
    connection.reserve_run_identity()
    connection.stop()

    connection.reserve_run_identity()
    await connection.run_prompt("do it")

    assert _run_end(socket)["status"] == "completed"


# ---- the chip for the app in use -------------------------------------------------


@pytest.mark.asyncio
async def test_the_app_in_use_shows_on_the_task_that_uses_it(tmp_path) -> None:
    store = SessionStore(tmp_path / "runs.db")
    windows: dict[str, _Socket] = {}
    connections: list[_Connection] = []
    hold = asyncio.Event()

    async def work() -> None:
        await hold.wait()

    for name in ("uses it", "does not"):
        session_id = await store.create_session("chat")
        windows[name] = _Socket()
        connection = _Connection(
            cast(WebSocket, windows[name]),
            _loop(_Model()),
            store=store,
            session_id=session_id,
            mode="chat",
        )
        connections.append(connection)
        run_registry.register_session_run(session_id, asyncio.create_task(work()))
        connection.watch_using_app()
    try:
        run_registry.set_using_app("Notepad", connections[0].session_id)
        async with asyncio.timeout(WAIT_S):
            while not windows["uses it"].told("using_app"):  # noqa: ASYNC110
                await asyncio.sleep(0.01)
        await asyncio.sleep(0.05)

        assert windows["uses it"].told("using_app") == [{"app": "Notepad"}]
        assert windows["does not"].told("using_app") == []
    finally:
        run_registry.set_using_app(None)
        hold.set()
        for connection in connections:
            watch = connection._using_app_watch
            assert watch is not None
            watch.cancel()
        await asyncio.sleep(0)


# ---- half of a character pair ------------------------------------------------------


@pytest.mark.asyncio
async def test_half_an_emoji_never_ends_a_run(tmp_path) -> None:
    # A model that escapes `/[\ud800-\udbff]/` once too little, a connected app
    # that cut its answer inside an emoji, and a stream that split one in two.
    class Broken(_Touch):
        parameters = {  # noqa: RUF012
            "type": "object",
            "properties": {"re": {"type": "string"}},
        }

        async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
            del args, ctx
            return ToolResult.success("cut \ud83d")

    class Splitting(_Model):
        async def stream(
            self, request: CompletionRequest
        ) -> AsyncIterator[StreamDone | StreamTextDelta]:
            self.requests.append(request)
            if len(self.requests) == 1:
                call = ToolCall(id="c1", name="touch", arguments='{"re": "\\ud83d"}')
                yield _done(
                    ChatMessage(role="assistant", content=None, tool_calls=[call]),
                    "tool_calls",
                )
                return
            for delta in ("a \ud83d", "\ude00 b \ud83d"):
                yield StreamTextDelta(delta)
            yield _done(ChatMessage(role="assistant", content=None))

    class Strict(_Socket):
        async def send_json(self, value: dict[str, Any]) -> None:
            # What the real socket does with a frame.
            json.dumps(value, ensure_ascii=False).encode("utf-8")
            await super().send_json(value)

    loop = _loop(Splitting(), Broken())
    connection, _socket, store, session_id = await _connection(tmp_path, loop)
    socket = Strict()
    connection._ws = cast(WebSocket, socket)

    await connection.run_prompt("find it")

    assert _run_end(socket)["status"] == "completed"
    said = "".join(payload["delta"] for payload in socket.told("message_delta"))
    assert said == "a 😀 b \ufffd"
    kept = [str(message.content) for message in await store.messages(session_id)]
    assert kept[2:] == ["cut \ufffd", "a 😀 b \ufffd"]


# ---- research: what is offered again, and what a report is called ------------------


@pytest.mark.asyncio
async def test_only_the_newest_research_run_is_offered_again(tmp_path) -> None:
    store = SessionStore(tmp_path / "runs.db")
    session_id = await store.create_session("research")

    async def research(run_id: str, stage: str, status: str) -> None:
        await store.create_run(session_id, run_id, f"turn-{run_id}")
        await store.save_research_run(
            run_id, session_id, stage=stage, state={"question": f"about {run_id}"}
        )
        await store.finish_run(run_id, status=status, outcome=status)

    await research("first", "reading", "cancelled")
    offered = (await _restored_research(store, session_id)).get("resumable")
    assert offered is not None
    assert (offered["run_id"], offered["question"]) == ("first", "about first")

    # Resumed, or asked again: either way its report is there now.
    await asyncio.sleep(0.02)
    await research("second", "delivered", "completed")
    assert "resumable" not in await _restored_research(store, session_id)


@pytest.mark.parametrize(
    ("markdown", "title"),
    [
        ("# Tides, explained\n\nText", "Tides, explained"),
        # How the research pipeline writes: its first heading is a section.
        ("## Findings\n\nThe tide turns twice.", "Why do tides turn twice a day?"),
        ("#\n\n## Findings", "Why do tides turn twice a day?"),
        # A comment in a code block, before or after the first heading.
        (
            "## Setup\n\n```bash\n# install the tool\npip install x\n```",
            "Why do tides turn twice a day?",
        ),
        ("```sh\n# a comment\n```\n# Tides, explained", "Tides, explained"),
        # A section further down is not what the whole report is called.
        ("## Findings\n\nText\n\n# Appendix", "Why do tides turn twice a day?"),
        ("Here is the report.\n\n# Tides, explained", "Tides, explained"),
    ],
)
def test_a_report_is_called_by_its_question(markdown: str, title: str) -> None:
    question = "Why do tides turn twice a day?\nWith sources, please."

    assert _report_title(markdown, question) == title
    assert _report_title("## Findings") == "Research report"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("text", "taken", "expected"),
    [
        ("focus on the north", True, True),
        ("too late", False, False),
        ("x" * 1_001, True, False),
    ],
)
async def test_a_research_run_says_whether_it_took_a_direction(
    tmp_path, text: str, taken: bool, expected: bool
) -> None:
    given: list[str] = []

    class _Pipeline:
        def steer(self, text: str) -> bool:
            given.append(text)
            return taken

    connection, _socket, _store, _id = await _connection(
        tmp_path, _loop(_Model()), "research"
    )
    connection._research_pipeline = cast(ResearchPipeline, _Pipeline())
    assert not await connection.take_typed(text), "no run is going"
    hold = asyncio.Event()

    async def work() -> None:
        await hold.wait()

    connection.attach_task(asyncio.create_task(work()))
    try:
        assert await connection.take_typed(text) is expected
        # Never cut: what is too long is left for the next message instead.
        assert given == ([text] if len(text) <= 1_000 else [])
    finally:
        hold.set()


# ---- editing an earlier prompt -------------------------------------------------------


@pytest.mark.asyncio
async def test_an_edited_prompt_forgets_what_was_read_after_it(tmp_path) -> None:
    (tmp_path / "a.txt").write_text("the user's text\n", encoding="utf-8")
    loop = _loop(_Model(_calls("touch"), _says("Read it.")), _Touch())
    connection, _socket, store, session_id = await _connection(tmp_path, loop, "coding")
    await connection.run_prompt("read a.txt")
    context = loop.tool_context
    context.saw(tmp_path / "a.txt", "f" * 64)
    context.delivered_guidance.add("src/AGENTS.md")

    await connection.begin_branch((await store.path(session_id))[0].seq)

    # Neither the file nor the folder's instructions are in this version any more:
    # write_file refuses a file the agent has not read.
    assert context.file_reads == {}
    assert context.delivered_guidance == set()


@pytest.mark.asyncio
async def test_going_back_says_which_files_it_kept(tmp_path, monkeypatch) -> None:
    async def nothing(*_args: object, **_kwargs: object) -> object:
        return object()

    async def restored(*_args: object, **_kwargs: object) -> RollbackResult:
        return RollbackResult(restored=1, removed=["new.txt"], left_out=[".env"])

    monkeypatch.setattr("app.ws.checkpoint_to_restore", nothing)
    monkeypatch.setattr("app.ws.restore_checkpoint", restored)
    connection, socket, _store, _id = await _connection(
        tmp_path, _loop(_Model()), "coding"
    )

    await connection.rewind(0, code=True, conversation=False)

    assert socket.told("notification")[0]["message"] == (
        "1 file restored, 1 removed, 1 kept."
    )
