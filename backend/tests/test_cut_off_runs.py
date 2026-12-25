"""A run cut off by a crash comes back with its question and what it had written.

Its messages are only stored when it ends, so a crash left the task without them, and
"Resume" asked the model about a request it had never read.
"""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from typing import Any, cast

import pytest
from fastapi import WebSocket

from app.agent.content import ContentPart, TextPart, parts_json
from app.agent.events import (
    ChatMessage,
    StateEvent,
    TextDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResultEvent,
)
from app.agent.loop import AgentLoop
from app.memory import recovery
from app.memory.db import SessionStore
from app.memory.recovery import CUT_OFF_TEXT
from app.ws import _Connection

Event = tuple[str, dict[str, Any]]


def _asked(text: str) -> list[Event]:
    return [("prompt_started", {"text": text}), _CALLING]


def _said(text: str) -> Event:
    return ("message_delta", {"delta": text})


_CALLING: Event = ("run_state", {"state": "calling_model"})


def _step(call_id: str, name: str, result: str | None, **arguments: Any) -> list[Event]:
    started: Event = (
        "tool_started",
        {"tool_call_id": call_id, "name": name, "arguments": arguments},
    )
    if result is None:
        return [started]
    return [
        started,
        (
            "tool_completed",
            {"tool_call_id": call_id, "name": name, "ok": True, "summary": result},
        ),
    ]


async def _cut_off(
    store: SessionStore,
    session_id: str,
    run_id: str,
    events: list[Event],
    *,
    retain_history: bool = True,
) -> None:
    """Record a run as the app does, up to a point, and never end it."""

    await store.create_run(
        session_id, run_id, f"turn-{run_id}", {}, retain_history=retain_history
    )
    for sequence, (event_type, payload) in enumerate(events, start=1):
        await store.append_run_event(
            run_id,
            sequence,
            event_type,
            {"type": event_type, "sequence": sequence, "payload": payload},
            1_000.0 + sequence,
        )


def _seen(messages: list[ChatMessage]) -> list[tuple[str, object]]:
    return [(message.role, message.content) for message in messages]


@pytest.fixture
def store(tmp_path) -> SessionStore:
    return SessionStore(tmp_path / "cut-off.db")


@pytest.mark.asyncio
async def test_the_question_and_the_partial_answer_come_back_once(store):
    session_id = await store.create_session("chat", title="Trip")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [*_asked("Plan three days in Rome"), _said("Day one: "), _said("the Forum")],
    )
    before = await store.get_session(session_id)

    assert await store.interrupt_incomplete_runs() == 1

    messages = await store.messages(session_id)
    assert _seen(messages) == [
        ("user", "Plan three days in Rome"),
        ("assistant", "Day one: the Forum"),
    ]
    assert [message.incomplete for message in messages] == [False, True]
    assert messages[-1].error_code == "backend_restarted"
    assert {entry.run_id for entry in await store.path(session_id)} == {"run-1"}
    # Opening Flow is not activity in the task.
    after = await store.get_session(session_id)
    assert before is not None and after is not None
    assert after.updated_at == before.updated_at
    assert [hit.session_id for hit in await store.search("Forum")] == [session_id]

    # Every later start, and one from a database reopened, leaves them alone.
    assert await store.interrupt_incomplete_runs() == 0
    assert await SessionStore(store._path).interrupt_incomplete_runs() == 0
    assert _seen(await store.messages(session_id)) == _seen(messages)


@pytest.mark.asyncio
async def test_it_follows_the_messages_already_there(store):
    session_id = await store.create_session("chat", title="Trip")
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="earlier"),
            ChatMessage(role="assistant", content="answered"),
        ],
        run_id="run-0",
    )
    await _cut_off(store, session_id, "run-1", [*_asked("and then"), _said("so")])

    await store.interrupt_incomplete_runs()

    assert [entry.seq for entry in await store.path(session_id)] == [0, 1, 2, 3]
    assert _seen(await store.messages(session_id))[2:] == [
        ("user", "and then"),
        ("assistant", "so"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("edited_seq", [0, 2])
async def test_an_edited_question_comes_back_as_another_version(store, edited_seq):
    session_id = await store.create_session("chat", title="Trip")
    for turn in ("one", "two"):
        await store.append_many(
            session_id,
            [
                ChatMessage(role="user", content=f"question {turn}"),
                ChatMessage(role="assistant", content=f"answer {turn}"),
            ],
            run_id=f"run-{turn}",
        )
    await store.begin_branch(session_id, edited_seq)
    await _cut_off(store, session_id, "run-3", [*_asked("changed"), _said("new")])

    await store.interrupt_incomplete_runs()

    path = await store.path(session_id)
    assert [entry.message.content for entry in path[-2:]] == ["changed", "new"]
    assert len(path) == edited_seq + 2
    # Beside the question it replaced, which can still be chosen.
    assert path[-2].branch_count == 2 and path[-2].branch_index == 1
    old = await store.select_branch(session_id, edited_seq)
    assert [entry.message.content for entry in old] == [
        "question one",
        "answer one",
        "question two",
        "answer two",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "events",
    [
        _asked("Summarise it"),
        [("prompt_started", {"text": "Summarise it"})],
        [*_asked("Summarise it"), ("thinking_delta", {"delta": "Hmm"})],
        [*_asked("Summarise it"), _said("  \n")],
    ],
)
async def test_a_run_that_had_written_nothing_keeps_its_question(store, events):
    session_id = await store.create_session("chat")
    await _cut_off(store, session_id, "run-1", events)

    await store.interrupt_incomplete_runs()

    messages = await store.messages(session_id)
    assert _seen(messages) == [("user", "Summarise it"), ("assistant", CUT_OFF_TEXT)]
    assert messages[-1].incomplete


@pytest.mark.asyncio
async def test_a_run_that_never_began_adds_nothing(store):
    session_id = await store.create_session("chat")
    await _cut_off(
        store, session_id, "run-1", [("run_snapshot", {"state": "planning"})]
    )

    assert await store.interrupt_incomplete_runs() == 1

    assert await store.messages(session_id) == []


@pytest.mark.asyncio
async def test_steps_come_back_paired_and_the_open_one_is_answered(store):
    session_id = await store.create_session("coding", title="Fix")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [
            *_asked("Fix the test"),
            ("thinking_delta", {"delta": "Look first."}),
            _said("Reading both."),
            # Two reads start together; the slower one answers last.
            *_step("c1", "read_file", None, file_path="a.py"),
            *_step("c2", "read_file", None, file_path="b.py"),
            ("tool_completed", {"tool_call_id": "c2", "ok": True, "summary": "B"}),
            ("tool_completed", {"tool_call_id": "c1", "ok": True, "summary": "A"}),
            ("steer_accepted", {"text": "Leave b.py alone"}),
            _CALLING,
            *_step("c3", "run_command", None, command="pytest"),
        ],
    )

    await store.interrupt_incomplete_runs()

    messages = await store.messages(session_id)
    assert [message.role for message in messages] == [
        "user",
        "assistant",
        "tool",
        "tool",
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    first, last_step = messages[1], messages[5]
    assert first.content == "Reading both."
    assert first.display_reasoning == "Look first."
    assert [(call.id, call.name, call.arguments) for call in first.tool_calls] == [
        ("c1", "read_file", '{"file_path": "a.py"}'),
        ("c2", "read_file", '{"file_path": "b.py"}'),
    ]
    assert [(m.tool_call_id, m.content) for m in messages[2:4]] == [
        ("c1", "A"),
        ("c2", "B"),
    ]
    assert messages[4].content == "Leave b.py alone"
    assert [call.id for call in last_step.tool_calls] == ["c3"]
    # Shown as failed, and the model is told not to take it as done.
    assert messages[6].tool_call_id == "c3"
    assert str(messages[6].content).startswith("ERROR: ")
    assert messages[7].content == CUT_OFF_TEXT and messages[7].incomplete


@pytest.mark.asyncio
async def test_an_answer_in_two_calls_is_one_message_and_checks_part_it(store):
    session_id = await store.create_session("coding", title="Fix")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [
            *_asked("Explain"),
            _said("It be"),
            _CALLING,
            _said("gins."),
            ("verification", {"status": "running", "round": 1}),
            ("verification", {"status": "failed", "round": 1}),
            _CALLING,
            _said("Fixing the check"),
        ],
    )

    await store.interrupt_incomplete_runs()

    assert _seen(await store.messages(session_id)) == [
        ("user", "Explain"),
        ("assistant", "It begins.\n\nFixing the check"),
    ]


@pytest.mark.asyncio
async def test_a_very_long_answer_and_output_come_back(store):
    session_id = await store.create_session("coding", title="Long")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [
            *_asked("Go"),
            ("context", {"context_budget": 8_000}),
            *_step("c1", "read_file", "x" * 500_000),
            _CALLING,
            *(_said(f"{index:05d} " * 200) for index in range(300)),
        ],
    )

    await store.interrupt_incomplete_runs()

    messages = await store.messages(session_id)
    assert messages[-1].content == "".join(
        f"{index:05d} " * 200 for index in range(300)
    )
    # What the model is shown of one output, as when the run ends by itself.
    assert len(str(messages[2].content)) < 10_000


@pytest.mark.asyncio
async def test_a_research_run_keeps_its_question_and_a_resumed_one_adds_no_second(
    store,
):
    session_id = await store.create_session("research", title="Tides")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [*_asked("Why are there tides?"), ("research_update", {"kind": "stage"})],
    )
    await store.interrupt_incomplete_runs()
    question = ("user", "Why are there tides?")
    assert _seen(await store.messages(session_id)) == [
        question,
        ("assistant", CUT_OFF_TEXT),
    ]

    # Resumed, it does not announce the question again, which is stored already.
    await _cut_off(store, session_id, "run-2", [_CALLING])
    await store.interrupt_incomplete_runs()
    assert len(await store.messages(session_id)) == 2

    await _cut_off(store, session_id, "run-3", [_CALLING, _said("The Moon")])
    await store.interrupt_incomplete_runs()
    stored = _seen(await store.messages(session_id))
    assert stored.count(question) == 1
    assert stored[-1] == ("assistant", "The Moon")


@pytest.mark.asyncio
async def test_a_private_run_is_never_restored(store):
    session_id = await store.create_session("chat", title="Private")
    await _cut_off(
        store,
        session_id,
        "run-1",
        [*_asked("secret question"), _said("secret answer")],
        retain_history=False,
    )

    await store.interrupt_incomplete_runs()

    assert await store.messages(session_id) == []
    assert await store.run_events("run-1") == []


@pytest.mark.asyncio
async def test_a_run_whose_messages_were_saved_is_left_alone(store):
    session_id = await store.create_session("chat", title="Saved")
    await _cut_off(store, session_id, "run-1", [*_asked("hi"), _said("hello")])
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content="hi"),
            ChatMessage(role="assistant", content="hello"),
        ],
        run_id="run-1",
    )

    await store.interrupt_incomplete_runs()

    assert _seen(await store.messages(session_id)) == [
        ("user", "hi"),
        ("assistant", "hello"),
    ]


@pytest.mark.asyncio
async def test_messages_from_before_they_named_their_run_count_as_saved(store):
    session_id = await store.create_session("chat", title="Old")
    await _cut_off(store, session_id, "run-1", [*_asked("hi"), _said("hello")])
    await store.append(session_id, ChatMessage(role="user", content="hi"))

    await store.interrupt_incomplete_runs()

    assert _seen(await store.messages(session_id)) == [("user", "hi")]


@pytest.mark.asyncio
async def test_one_an_earlier_version_marked_is_restored_unless_the_task_went_on(store):
    left, continued = (
        await store.create_session("chat", title="Left"),
        await store.create_session("chat", title="Went on"),
    )
    for session_id, run_id in ((left, "run-left"), (continued, "run-old")):
        await _cut_off(store, session_id, run_id, [*_asked("asked"), _said("part")])
    _marked_by_an_earlier_start(store)
    await store.create_run(continued, "run-new", "turn-new", {})
    await store.append_many(
        continued, [ChatMessage(role="user", content="asked again")], run_id="run-new"
    )
    await store.finish_run("run-new", status="completed", outcome="success")

    assert await store.interrupt_incomplete_runs() == 0

    assert _seen(await store.messages(left)) == [
        ("user", "asked"),
        ("assistant", "part"),
    ]
    # Put after the newer question, it would read as if it had been asked later.
    assert _seen(await store.messages(continued)) == [("user", "asked again")]


@pytest.mark.asyncio
async def test_attached_files_come_back_with_the_question(store):
    session_id = await store.create_session("chat", title="File")
    parts = [TextPart(text="Read this"), TextPart(text="attachment:abc\nnotes.txt")]
    await _cut_off(
        store,
        session_id,
        "run-1",
        [
            (
                "prompt_started",
                {"text": "Read this", "content_parts": parts_json(list(parts))},
            )
        ],
    )
    other = await store.create_session("chat", title="Damaged")
    await _cut_off(
        store,
        other,
        "run-2",
        [("prompt_started", {"text": "Read this", "content_parts": "[{"})],
    )

    await store.interrupt_incomplete_runs()

    assert (await store.messages(session_id))[0].content == parts
    assert (await store.messages(other))[0].content == "Read this"


@pytest.mark.asyncio
async def test_a_damaged_run_does_not_keep_the_others_or_flow_from_opening(
    store, monkeypatch
):
    first = await store.create_session("chat", title="A")
    second = await store.create_session("chat", title="B")
    await _cut_off(store, first, "run-1", [*_asked("one"), _said("1")])
    await _cut_off(store, second, "run-2", [*_asked("two"), _said("2")])
    with closing(sqlite3.connect(store._path)) as conn, conn:
        conn.execute(
            "UPDATE run_events SET payload_json='{' WHERE run_id='run-2' "
            "AND event_type='message_delta'"
        )
    insert = store._insert_messages

    def failing(conn, session_id, *rest):
        insert(conn, session_id, *rest)
        if session_id == first:
            raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(store, "_insert_messages", failing)
    await store.interrupt_incomplete_runs()
    assert await store.messages(first) == []
    assert _seen(await store.messages(second)) == [
        ("user", "two"),
        ("assistant", CUT_OFF_TEXT),
    ]

    # The next start tries again what this one could not write.
    monkeypatch.undo()
    await store.interrupt_incomplete_runs()
    assert _seen(await store.messages(first)) == [("user", "one"), ("assistant", "1")]


class _HangingLoop:
    """Answers with some text and a step, then waits for good."""

    max_turns = 25
    steps_taken = 1

    def __init__(self) -> None:
        self.history: list[ChatMessage] = []
        self.context_summary = None
        self.reached = asyncio.Event()

    def take_steering(self) -> list[str]:
        return []

    def seal_failed_turn(self) -> None:
        return None

    async def run_turn(self, text, *, cancel=None, max_turns=None):
        yield StateEvent(state="calling_model")
        yield TextDeltaEvent(delta="Looking.")
        yield ToolCallEvent(name="read_file", args={"file_path": "a"}, tool_call_id="c")
        yield ToolResultEvent(name="read_file", ok=True, summary="A", tool_call_id="c")
        yield StateEvent(state="calling_model")
        yield TextDeltaEvent(delta="It says ")
        yield StateEvent(state="calling_model")
        self.reached.set()
        await asyncio.Event().wait()


class _Socket:
    async def send_json(self, _value: dict[str, Any]) -> None:
        return None


@pytest.mark.asyncio
async def test_the_events_a_real_run_leaves_are_enough(tmp_path):
    """The connection's own events, read by a second process as a crash leaves them."""

    store = SessionStore(tmp_path / "crash.db")
    session_id = await store.create_session("coding", title="Crash")
    loop = _HangingLoop()
    connection = _Connection(
        cast(WebSocket, _Socket()),
        cast(AgentLoop, loop),
        store=store,
        session_id=session_id,
        mode="coding",
        audit_enabled=False,
    )
    asked: list[ContentPart] = [
        TextPart(text="What does it say?"),
        TextPart(text="attachment:abc\nnotes.txt"),
    ]
    run = asyncio.create_task(connection.run_prompt("What does it say?", asked))
    await asyncio.wait_for(loop.reached.wait(), 10)

    await SessionStore(tmp_path / "crash.db").interrupt_incomplete_runs()
    messages = await store.messages(session_id)
    run.cancel()
    await asyncio.gather(run, return_exceptions=True)

    assert [(m.role, m.content) for m in messages] == [
        ("user", asked),
        ("assistant", "Looking."),
        ("tool", "A"),
        ("assistant", "It says "),
    ]
    assert messages[1].tool_calls[0].name == "read_file"
    assert messages[3].incomplete


def _marked_by_an_earlier_start(store: SessionStore) -> None:
    with closing(sqlite3.connect(store._path)) as conn, conn:
        conn.execute(
            "UPDATE runs SET status='failed', outcome='interrupted', "
            "error_code='backend_restarted', completed_at=started_at + 5 "
            "WHERE completed_at IS NULL"
        )


@pytest.mark.asyncio
async def test_two_starts_at_once_restore_a_turn_once(store, monkeypatch):
    session_id = await store.create_session("chat", title="Trip")
    await _cut_off(store, session_id, "run-1", [*_asked("Plan Rome"), _said("Day one")])
    choose = recovery.cut_off_runs
    other_starts = [SessionStore(store._path)]

    def and_another_start(conn, *args):
        """The other one does all its work after this one has read the list."""

        runs = choose(conn, *args)
        conn.commit()
        while other_starts:
            other_starts.pop()._interrupt_incomplete_runs_sync()
        return runs

    monkeypatch.setattr(recovery, "cut_off_runs", and_another_start)
    await store.interrupt_incomplete_runs()

    assert _seen(await store.messages(session_id)) == [
        ("user", "Plan Rome"),
        ("assistant", "Day one"),
    ]


_CALL = ToolCall(id="c1", name="read_file", arguments='{"file_path":"a.py"}')
_WHOLE_TURN = [
    ChatMessage(role="user", content="Fix it"),
    ChatMessage(role="assistant", content="Reading.", tool_calls=[_CALL]),
    ChatMessage(role="tool", content="A", tool_call_id="c1", name="read_file"),
    ChatMessage(role="assistant", content="Fixed, and tested."),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "events",
    [
        _asked("Fix it"),
        [*_asked("Fix it"), _said("Read")],
        [*_asked("Fix it"), _said("Reading."), *_step("c1", "read_file", None)],
        [
            *_asked("Fix it"),
            _said("Reading."),
            *_step("c1", "read_file", "A"),
            _CALLING,
            _said("Fixed, "),
        ],
    ],
    ids=["asked", "writing", "in a step", "answering"],
)
async def test_a_run_that_went_on_elsewhere_takes_the_place_of_its_part(store, events):
    """A second Flow started on the same data while the first still worked."""

    session_id = await store.create_session("coding", title="Fix")
    before = [
        ChatMessage(role="user", content="earlier"),
        ChatMessage(role="assistant", content="answered"),
    ]
    await store.append_many(session_id, before, run_id="run-0")
    await _cut_off(store, session_id, "run-1", events)
    await SessionStore(store._path).interrupt_incomplete_runs()
    assert len(await store.messages(session_id)) > 3

    await store.append_many(session_id, _WHOLE_TURN, run_id="run-1")

    path = await store.path(session_id)
    assert _seen([entry.message for entry in path]) == _seen([*before, *_WHOLE_TURN])
    assert [entry.seq for entry in path] == [0, 1, 2, 3, 4, 5]
    assert all(entry.branch_count == 1 for entry in path)
    assert [hit.session_id for hit in await store.search("tested")] == [session_id]


@pytest.mark.asyncio
async def test_a_restored_part_that_is_not_all_in_the_turn_stays(store):
    session_id = await store.create_session("chat", title="Trip")
    await _cut_off(
        store, session_id, "run-1", [*_asked("Plan Rome"), _said("Day 1: X")]
    )
    await store.interrupt_incomplete_runs()

    whole = [
        ChatMessage(role="user", content="Plan Rome"),
        ChatMessage(role="assistant", content="Day 1: something else"),
    ]
    await store.append_many(session_id, whole, run_id="run-1")

    assert [content for _role, content in _seen(await store.messages(session_id))] == [
        "Plan Rome",
        "Day 1: X",
        "Plan Rome",
        "Day 1: something else",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("went_on", ["another question", "an edited one"])
async def test_a_restored_part_the_user_went_on_from_stays(store, went_on):
    session_id = await store.create_session("chat", title="Trip")
    await _cut_off(store, session_id, "run-1", [*_asked("Plan Rome"), _said("Day")])
    await store.interrupt_incomplete_runs()
    if went_on == "an edited one":
        await store.begin_branch(session_id, 0)
    await store.create_run(session_id, "run-2", "turn-2", {})
    newer = [
        ChatMessage(role="user", content=went_on),
        ChatMessage(role="assistant", content="Fine"),
    ]
    await store.append_many(session_id, newer, run_id="run-2")

    whole = [
        ChatMessage(role="user", content="Plan Rome"),
        ChatMessage(role="assistant", content="Day one: the Forum"),
    ]
    await store.append_many(session_id, whole, run_id="run-1")

    entries, _leaf = await store.export_tree(session_id)
    stored = [entry.message.content for entry in entries]
    assert stored == [
        "Plan Rome",
        "Day",
        went_on,
        "Fine",
        "Plan Rome",
        "Day one: the Forum",
    ]


@pytest.mark.asyncio
async def test_what_a_run_saved_itself_is_never_taken_back(store):
    """It saved a part, a second Flow started, and then it saved the rest."""

    session_id = await store.create_session("coding", title="Fix")
    await _cut_off(store, session_id, "run-1", _asked("Fix it"))
    await store.append_many(session_id, _WHOLE_TURN[:3], run_id="run-1")
    await SessionStore(store._path).interrupt_incomplete_runs()

    await store.append_many(session_id, _WHOLE_TURN[3:], run_id="run-1")

    assert _seen(await store.messages(session_id)) == _seen(_WHOLE_TURN)


@pytest.mark.asyncio
async def test_an_answer_without_its_question_is_not_put_under_another(store):
    """Flow 2.1.0 did not record the question among a run's events."""

    session_id = await store.create_session("chat", title="Old")
    stopped = [
        ChatMessage(role="user", content="earlier"),
        ChatMessage(role="assistant", content="stopped he", incomplete=True),
    ]
    await store.append_many(session_id, stopped, run_id="run-0")
    await _cut_off(store, session_id, "run-1", [_CALLING, _said("Partial answer")])
    research = await store.create_session("research", title="Old research")
    await _cut_off(store, research, "run-2", [_CALLING, _said("Partial report")])

    await store.interrupt_incomplete_runs()

    assert _seen(await store.messages(session_id)) == _seen(stopped)
    assert await store.messages(research) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("marked", ["by an earlier start", "by this one"])
async def test_a_turn_lost_before_the_update_stays_out_of_a_rewound_task(store, marked):
    """An earlier version lost the turn; then the user went back, and closed Flow.
    Going back before asking, as an edited question does, is another matter."""

    session_id = await store.create_session("chat", title="Rewound")
    for turn in ("one", "two"):
        await store.append_many(
            session_id,
            [
                ChatMessage(role="user", content=f"question {turn}"),
                ChatMessage(role="assistant", content=f"answer {turn}"),
            ],
            run_id=f"run-{turn}",
        )
    if marked == "by this one":
        await store.begin_branch(session_id, 2)
    await _cut_off(store, session_id, "run-3", [*_asked("lost"), _said("part")])
    if marked == "by an earlier start":
        _marked_by_an_earlier_start(store)
        await store.begin_branch(session_id, 2)

    await store.interrupt_incomplete_runs()

    shown = [content for _role, content in _seen(await store.messages(session_id))]
    assert shown == [
        "question one",
        "answer one",
        *(["lost", "part"] if marked == "by this one" else []),
    ]


@pytest.mark.asyncio
async def test_half_a_character_pair_does_not_lose_the_turn(store):
    session_id = await store.create_session("chat")
    broken = "ok \ud83d"
    await store.append_many(
        session_id,
        [
            ChatMessage(role="user", content=[TextPart(text=broken)]),
            ChatMessage(role="assistant", content=broken, display_reasoning=broken),
            ChatMessage(role="tool", content=broken, tool_call_id="c", name=broken),
        ],
    )
    await store.set_title(session_id, broken)
    await store.upsert_artifact(
        "a1", session_id, run_id=None, kind="report", title=broken, content=broken
    )

    mended = "ok \ufffd"
    messages = await store.messages(session_id)
    assert messages[0].content == [TextPart(text=mended)]
    assert [message.content for message in messages[1:]] == [mended, mended]
    assert messages[1].display_reasoning == mended
    session = await store.get_session(session_id)
    assert session is not None and session.title == mended
    assert (await store.artifacts(session_id))[0].content == mended
