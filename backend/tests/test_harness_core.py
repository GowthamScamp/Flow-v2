"""The harness core on its own (docs/v3/PLAN.md, Phase 1).

These drive ``app.harness.core.run_turn`` through a minimal conversation, with
no ``AgentLoop``: what Pi's agent loop guarantees (event order, steering after
the tools, every call answered on Stop, reads together and writes in order) and
what each hook point may do (end the turn, refuse its end, answer a call).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pytest

from app.agent.cancel import CancelToken
from app.agent.content import content_text
from app.agent.events import (
    AgentEvent,
    ChatMessage,
    ErrorEvent,
    StateEvent,
    TextDeltaEvent,
    ToolCall,
    TurnEndEvent,
    Usage,
    UsageEvent,
)
from app.harness.core import (
    Answer,
    CallState,
    Extension,
    Fitted,
    GoOn,
    Stop,
    TurnIO,
    TurnState,
    ended,
    run_turn,
    run_with_follow_ups,
)
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry


def _calls(*calls: tuple[str, str, dict[str, Any]]) -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(i, n, json.dumps(a)) for i, n, a in calls],
        ),
        stop_reason="tool_calls",
    )


def _answer(text: str) -> CompletionResult:
    return CompletionResult(
        message=ChatMessage(role="assistant", content=text), stop_reason="end_turn"
    )


@dataclass
class Conversation:
    """The smallest conversation the core can run in."""

    replies: list[CompletionResult]
    tools: ToolRegistry
    history: list[ChatMessage] = field(default_factory=list)
    steering: list[str] = field(default_factory=list)
    requests: list[CompletionRequest] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    on_call: Callable[[int], None] | None = None

    async def _stream(
        self, request: CompletionRequest, cancel: CancelToken | None
    ) -> AsyncGenerator[StreamEvent, None]:
        self.requests.append(request)
        if self.on_call is not None:
            self.on_call(len(self.requests))
        result = self.replies.pop(0)
        if result.message.content:
            yield StreamTextDelta(delta=content_text(result.message.content))
        yield StreamDone(result)

    async def _fit(
        self, messages: list[ChatMessage], cancel: CancelToken | None
    ) -> Fitted:
        return Fitted(messages, input_tokens=10, reserve=0)

    def _steer(self) -> list[str]:
        taken, self.steering = self.steering, []
        return taken

    def io(self) -> TurnIO:
        def stopped() -> list[AgentEvent]:
            return [StateEvent(state="stopped"), TurnEndEvent(stopped=True)]

        return TurnIO(
            history=self.history,
            tools=self.tools,
            pending_text=self.pending,
            take_steering=self._steer,
            request_history=lambda: list(self.history),
            resolve=None,
            fit_context=self._fit,
            build_request=lambda messages: CompletionRequest(
                messages=messages, tools=self.tools.schemas()
            ),
            stream=self._stream,
            usage_event=lambda result, tokens: UsageEvent(
                usage=Usage(prompt_tokens=tokens),
                context_tokens=tokens,
                context_budget=0,
            ),
            record_partial=lambda code: False,
            stopped=stopped,
            graceful_stop=lambda reason: ended(TextDeltaEvent(delta=reason)),
            on_round=lambda steps: None,
            observation_limit=32_000,
        )


class Note(Tool):
    """Records when each call starts and ends, so order can be checked."""

    name = "read_file"
    description = "Read."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"file_path": {"type": "string"}},
        "required": ["file_path"],
    }

    def __init__(
        self,
        log: list[str],
        *,
        wait_for: int = 0,
        on_start: Callable[[], None] | None = None,
    ) -> None:
        self.log = log
        #: Each call waits until this many calls have started (0: no wait).
        self.wait_for = wait_for
        self.on_start = on_start
        self.started = 0
        self.all_started = asyncio.Event()

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.log.append(f"start {args['file_path']}")
        self.started += 1
        if self.on_start is not None:
            self.on_start()
        if self.wait_for:
            if self.started >= self.wait_for:
                self.all_started.set()
            await self.all_started.wait()
        await asyncio.sleep(0)
        self.log.append(f"end {args['file_path']}")
        return ToolResult.success(f"read {args['file_path']}")


class Write(Note):
    name = "write_file"


def _registry(*tools: Tool) -> ToolRegistry:
    registry = ToolRegistry(ToolContext())
    for tool in tools:
        registry.register(tool)
    return registry


async def _run(
    conversation: Conversation,
    extensions: list[Extension] | None = None,
    *,
    limit: int = 10,
    cancel: CancelToken | None = None,
) -> list[AgentEvent]:
    return [
        event
        async for event in run_turn(
            conversation.io(), extensions or [], "go", limit=limit, cancel=cancel
        )
    ]


def _types(events: list[AgentEvent]) -> list[str]:
    return [
        f"{event.type}:{event.state}" if isinstance(event, StateEvent) else event.type
        for event in events
        if event.type != "usage"
    ]


@pytest.mark.asyncio
async def test_a_round_yields_its_events_in_order_and_the_turn_ends_once() -> None:
    log: list[str] = []
    conversation = Conversation(
        [_calls(("1", "read_file", {"file_path": "a"})), _answer("done")],
        _registry(Note(log)),
    )

    events = await _run(conversation)

    assert _types(events) == [
        "state:calling_model",
        "state:running_tool",
        "tool_call",
        "tool_result",
        "state:calling_model",
        "text_delta",
        "state:done",
        "turn_end",
    ]
    assert [m.role for m in conversation.history] == [
        "user",
        "assistant",
        "tool",
        "assistant",
    ]


@pytest.mark.asyncio
async def test_steering_goes_in_after_the_tools_before_the_next_call() -> None:
    conversation = Conversation(
        [_calls(("1", "read_file", {"file_path": "a"})), _answer("done")],
        _registry(Note([])),
    )

    def type_it(call: int) -> None:
        if call == 1:
            conversation.steering.append("look at b instead")

    conversation.on_call = type_it

    await _run(conversation)

    second = [m.role for m in conversation.requests[1].messages]
    assert second == ["user", "assistant", "tool", "user"]
    assert conversation.requests[1].messages[-1].content == "look at b instead"


@pytest.mark.asyncio
async def test_stop_while_a_tool_runs_answers_every_call() -> None:
    token = CancelToken()
    log: list[str] = []
    # The write presses Stop as it starts, then waits for a second call that
    # never comes: only Stop can end it.
    conversation = Conversation(
        [
            _calls(
                ("1", "write_file", {"file_path": "a"}),
                ("2", "write_file", {"file_path": "b"}),
            )
        ],
        _registry(Write(log, wait_for=2, on_start=token.cancel)),
    )

    events = await asyncio.wait_for(_run(conversation, cancel=token), timeout=5)

    assert isinstance(events[-1], TurnEndEvent) and events[-1].stopped
    answered = [m.tool_call_id for m in conversation.history if m.role == "tool"]
    assert answered == ["1", "2"]
    assert log == ["start a"]  # b never started


@pytest.mark.asyncio
async def test_reads_start_together_and_writes_run_one_by_one() -> None:
    reads: list[str] = []
    read_conversation = Conversation(
        [
            _calls(
                ("1", "read_file", {"file_path": "a"}),
                ("2", "read_file", {"file_path": "b"}),
            ),
            _answer("done"),
        ],
        # Each read waits for both to have started: run one by one, the first
        # would wait for ever.
        _registry(Note(reads, wait_for=2)),
    )

    await asyncio.wait_for(_run(read_conversation), timeout=5)
    assert reads[:2] == ["start a", "start b"]

    writes: list[str] = []
    write_conversation = Conversation(
        [
            _calls(
                ("1", "write_file", {"file_path": "a"}),
                ("2", "write_file", {"file_path": "b"}),
            ),
            _answer("done"),
        ],
        _registry(Write(writes)),
    )
    await _run(write_conversation)
    assert writes == ["start a", "end a", "start b", "end b"]


@pytest.mark.asyncio
async def test_an_unknown_tool_and_bad_arguments_become_observations() -> None:
    conversation = Conversation(
        [
            _calls(("1", "nope", {})),
            _calls(("2", "read_file", {"wrong": 1})),
            _answer("sorry"),
        ],
        _registry(Note([])),
    )

    events = await _run(conversation)

    results = [e for e in events if e.type == "tool_result"]
    assert [r.ok for r in results] == [False, False]
    assert "unknown tool" in results[0].summary
    assert isinstance(events[-1], TurnEndEvent) and not events[-1].stopped


class Recorder(Extension):
    def __init__(self, name: str, log: list[str]) -> None:
        self.name = name
        self.log = log

    def start_turn(self, state: TurnState) -> None:
        self.log.append(f"{self.name}.start_turn")

    def before_round(self, state: TurnState) -> Stop | None:
        self.log.append(f"{self.name}.before_round")
        return None

    def after_tool_call(self, state: TurnState, call: CallState) -> None:
        self.log.append(f"{self.name}.after_tool_call")

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        self.log.append(f"{self.name}.after_round")
        return []


@pytest.mark.asyncio
async def test_hooks_run_in_the_order_the_extensions_are_given() -> None:
    log: list[str] = []
    conversation = Conversation(
        [_calls(("1", "read_file", {"file_path": "a"})), _answer("done")],
        _registry(Note([])),
    )

    await _run(conversation, [Recorder("a", log), Recorder("b", log)])

    assert log == [
        "a.start_turn",
        "b.start_turn",
        "a.before_round",
        "b.before_round",
        "a.after_tool_call",
        "b.after_tool_call",
        "a.after_round",
        "b.after_round",
        "a.before_round",
        "b.before_round",
    ]


class EndAfterFirstRound(Extension):
    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        return Stop(ended(TextDeltaEvent(delta="enough")))


@pytest.mark.asyncio
async def test_after_round_may_end_the_turn_with_its_own_events() -> None:
    conversation = Conversation(
        [_calls(("1", "read_file", {"file_path": "a"})), _answer("never")],
        _registry(Note([])),
    )

    events = await _run(conversation, [EndAfterFirstRound()])

    assert _types(events)[-3:] == ["text_delta", "state:done", "turn_end"]
    assert len(conversation.requests) == 1


class NotYet(Extension):
    """Refuses the first end of the turn, once."""

    def __init__(self) -> None:
        self.refused = False

    def finish_turn(self, state: TurnState, answer: Answer) -> GoOn | None:
        if self.refused:
            return None
        self.refused = True
        return GoOn("Check your work first.")


@pytest.mark.asyncio
async def test_finish_turn_sends_the_model_back_with_a_nudge_sent_once() -> None:
    conversation = Conversation([_answer("first"), _answer("checked")], _registry())

    await _run(conversation, [NotYet()])

    assert conversation.requests[1].messages[-1].content == "Check your work first."
    assert not any(m.content == "Check your work first." for m in conversation.history)
    assert [content_text(m.content) for m in conversation.history] == [
        "go",
        "first",
        "checked",
    ]


class AnswerInstead(Extension):
    def before_tool_call(
        self, state: TurnState, call: CallState
    ) -> Callable[[], Awaitable[ToolResult]] | None:
        async def refuse() -> ToolResult:
            return ToolResult.failure("not now")

        return refuse


@pytest.mark.asyncio
async def test_before_tool_call_may_answer_a_call_instead_of_running_it() -> None:
    log: list[str] = []
    conversation = Conversation(
        [_calls(("1", "write_file", {"file_path": "a"})), _answer("ok")],
        _registry(Write(log)),
    )

    events = await _run(conversation, [AnswerInstead()])

    assert log == []
    [result] = [e for e in events if e.type == "tool_result"]
    assert not result.ok and "not now" in result.summary


@pytest.mark.asyncio
async def test_the_round_limit_is_a_safety_net_without_extensions() -> None:
    conversation = Conversation(
        [_calls((str(n), "read_file", {"file_path": f"f{n}"})) for n in range(5)],
        _registry(Note([])),
    )

    events = await _run(conversation, limit=2)

    # No extension enforces the limit here, so the core ends at limit + 1
    # rounds with the graceful stop.
    assert len(conversation.requests) == 3
    assert isinstance(events[-1], TurnEndEvent)
    assert any(isinstance(e, TextDeltaEvent) and "max turns" in e.delta for e in events)


# ---- the outer loop: follow-ups (Pi's getFollowUpMessages) -------------------


def _passes(
    said: list[str], *, failing: tuple[str, ...] = (), stopped: tuple[str, ...] = ()
) -> Callable[[str | list[Any]], AsyncGenerator[AgentEvent, None]]:
    """Each pass records its message and ends as told."""

    async def one_pass(message: str | list[Any]) -> AsyncGenerator[AgentEvent, None]:
        text = str(message)
        said.append(text)
        if text in failing:
            yield ErrorEvent(message="no", code="provider_error")
        yield StateEvent(state="done")
        yield TurnEndEvent(stopped=text in stopped)

    return one_pass


def _asks(
    replies: list[str | None], seen: list[bool]
) -> Callable[[bool, CancelToken | None], Awaitable[str | list[Any] | None]]:
    async def follow_up(healthy: bool, cancel: CancelToken | None) -> str | None:
        seen.append(healthy)
        return replies.pop(0) if replies else None

    return follow_up


@pytest.mark.asyncio
async def test_a_follow_up_starts_another_pass_and_the_run_ends_once() -> None:
    said: list[str] = []
    checks: list[bool] = []
    steering: list[bool] = []

    events = [
        event
        async for event in run_with_follow_ups(
            _passes(said),
            (_asks(["fix the test"], checks), _asks(["and the docs"], steering)),
            "do it",
        )
    ]

    # The first follow-up with more work wins; the later ones are asked only
    # once the earlier ones have none.
    assert said == ["do it", "fix the test", "and the docs"]
    assert checks == [True, True, True]
    assert steering == [True, True]
    assert [e.type for e in events].count("turn_end") == 1
    assert events[-1].type == "turn_end"
    assert [e.type for e in events].count("state") == 3


@pytest.mark.asyncio
async def test_a_pass_that_failed_or_was_stopped_is_not_healthy() -> None:
    said: list[str] = []
    seen: list[bool] = []

    events = [
        event
        async for event in run_with_follow_ups(
            _passes(said, failing=("one",), stopped=("two",)),
            (_asks(["two", None], seen),),
            "one",
        )
    ]

    assert said == ["one", "two"]
    assert seen == [False, False]
    # The run's one end is the last pass's: stopped.
    [end] = [e for e in events if isinstance(e, TurnEndEvent)]
    assert end.stopped


# ---- a tool's details and terminate (Pi's tool results) ----------------------


class Finish(Tool):
    """Answers, ends the turn, and leaves the window something to show."""

    name = "finish"
    description = "Finish."
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult(
            ok=True, output="finished", details={"rows": 3}, terminate=True
        )


@pytest.mark.asyncio
async def test_when_every_call_ends_the_turn_the_model_is_not_asked_again() -> None:
    conversation = Conversation(
        [_calls(("1", "finish", {})), _answer("never")], _registry(Finish())
    )

    events = await _run(conversation)

    assert len(conversation.requests) == 1
    assert _types(events)[-2:] == ["state:done", "turn_end"]
    assert [m.role for m in conversation.history] == ["user", "assistant", "tool"]
    # The details reach the window, and never the model.
    [result] = [e for e in events if e.type == "tool_result"]
    assert result.details == {"rows": 3}
    assert "rows" not in str(conversation.history[-1].content)


@pytest.mark.asyncio
async def test_one_call_of_two_ending_the_turn_is_not_enough() -> None:
    conversation = Conversation(
        [
            _calls(("1", "finish", {}), ("2", "read_file", {"file_path": "a"})),
            _answer("done"),
        ],
        _registry(Finish(), Note([])),
    )

    await _run(conversation)

    assert len(conversation.requests) == 2


@pytest.mark.asyncio
async def test_what_the_user_typed_is_still_read_before_the_turn_ends() -> None:
    conversation = Conversation(
        [_calls(("1", "finish", {})), _answer("ok")], _registry(Finish())
    )

    def type_it(call: int) -> None:
        if call == 1:
            conversation.steering.append("one more thing")

    conversation.on_call = type_it

    await _run(conversation)

    assert len(conversation.requests) == 2
    said = [
        str(m.content) for m in conversation.requests[1].messages if m.role == "user"
    ]
    assert said[-1] == "one more thing"


def test_details_go_on_the_wire_only_when_a_tool_gave_some() -> None:
    from app.agent.events import ToolResultEvent
    from app.protocol import canonical_event_payloads

    def completed(event: ToolResultEvent) -> dict[str, Any]:
        [payload] = [
            p for kind, p in canonical_event_payloads(event) if kind == "tool_completed"
        ]
        return payload

    plain = ToolResultEvent(name="read_file", ok=True, summary="text", tool_call_id="1")
    rich = ToolResultEvent(
        name="finish", ok=True, summary="done", tool_call_id="2", details={"rows": 3}
    )

    assert "details" not in completed(plain)
    assert completed(rich)["details"] == {"rows": 3}
