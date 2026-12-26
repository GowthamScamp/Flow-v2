"""A message typed while the agent works reaches it at its next step."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

import pytest

from app.agent.coding_run import CodingRun
from app.agent.events import AgentEvent, ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.base import ApprovalMode, Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry


class _Scripted(MockLLMClient):
    """Replies in order, and keeps what each request contained."""

    def __init__(self, turns: list[MockTurn], on_call=None, cut_off: int = 0) -> None:
        super().__init__(turns)
        self.requests: list[list[ChatMessage]] = []
        self.on_call = on_call
        #: The call whose answer the output limit cuts off.
        self.cut_off = cut_off

    async def stream(self, request: CompletionRequest):
        self.requests.append(list(request.messages))
        if self.on_call is not None:
            self.on_call(len(self.requests))
        async for event in super().stream(request):
            if event.type == "done" and len(self.requests) == self.cut_off:
                event.result.stop_reason = "max_tokens"
            yield event


class _Look(Tool):
    name = "look"
    description = "Look."
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    async def execute(self, args, ctx) -> ToolResult:
        return ToolResult.success("seen")


def _loop(llm: _Scripted, tmp_path: Path) -> AgentLoop:
    registry = ToolRegistry(
        ToolContext(workspace_dir=str(tmp_path), approval_mode=ApprovalMode.FULL)
    )
    registry.register(_Look())
    return AgentLoop(llm, registry, "system")


def _call() -> MockTurn:
    return MockTurn(tool_calls=[ToolCall(id="c1", name="look", arguments="{}")])


def _said(messages: list[ChatMessage]) -> list[str]:
    return [str(m.content) for m in messages if m.role == "user"]


async def _finish(run: CodingRun, prompt: str) -> None:
    async for _ in run.turns(prompt):
        pass


@pytest.mark.asyncio
async def test_it_reaches_the_model_at_its_next_step(tmp_path: Path) -> None:
    holder: dict[str, CodingRun] = {}

    def type_it(call: int) -> None:
        if call == 1:
            assert holder["run"].steer("use the other file")

    llm = _Scripted([_call(), MockTurn(text="done")], on_call=type_it)
    loop = _loop(llm, tmp_path)
    holder["run"] = CodingRun(loop)

    await _finish(holder["run"], "start")

    assert "use the other file" in _said(llm.requests[1])
    assert loop.history[-1].content == "done"
    assert [str(m.content) for m in loop.history if m.role == "user"] == [
        "start",
        "use the other file",
    ]


@pytest.mark.asyncio
async def test_it_follows_the_tool_results_so_the_history_stays_valid(
    tmp_path: Path,
) -> None:
    holder: dict[str, CodingRun] = {}

    def type_it(call: int) -> None:
        if call == 1:
            holder["run"].steer("wait")

    llm = _Scripted([_call(), MockTurn(text="ok")], on_call=type_it)
    loop = _loop(llm, tmp_path)
    holder["run"] = CodingRun(loop)

    await _finish(holder["run"], "start")

    roles = [m.role for m in loop.history if m.role != "system"]
    assert roles == ["user", "assistant", "tool", "user", "assistant"]


@pytest.mark.asyncio
async def test_typed_during_the_final_answer_it_still_gets_read(tmp_path: Path) -> None:
    holder: dict[str, CodingRun] = {}

    def type_it(call: int) -> None:
        if call == 1:
            holder["run"].steer("one more thing")

    llm = _Scripted(
        [
            MockTurn(text="first answer"),
            MockTurn(text="second answer"),
        ],
        on_call=type_it,
    )
    loop = _loop(llm, tmp_path)
    holder["run"] = CodingRun(loop)

    await _finish(holder["run"], "start")

    assert "one more thing" in _said(llm.requests[1])
    assert loop.history[-1].content == "second answer"


@pytest.mark.asyncio
async def test_typed_as_the_run_ends_it_is_refused_not_taken_unread(
    tmp_path: Path,
) -> None:
    # The run's one end comes after its last look for late steering (3.0,
    # ADR-062). Typed while that end is handled, a message must be refused, so
    # the window queues it, instead of being taken and never read.
    llm = _Scripted([MockTurn(text="done")])
    run = CodingRun(_loop(llm, tmp_path))

    taken = [
        run.steer("one more thing")
        async for event in run.turns("start")
        if event.type == "turn_end"
    ]

    assert taken == [False]
    assert run.unread() == []


@pytest.mark.asyncio
async def test_once_the_run_is_over_it_is_refused_not_lost(tmp_path: Path) -> None:
    llm = _Scripted([MockTurn(text="done")])
    run = CodingRun(_loop(llm, tmp_path))

    assert not run.steer("too early")
    await _finish(run, "start")

    assert not run.steer("too late")
    assert run.unread() == []


# ---- when the window may show it as read ---------------------------------------


def _shape(events: list[AgentEvent]) -> list[str]:
    """The run as a reader sees it: what was written, and where a message was read."""

    shape: list[str] = []
    for event in events:
        if event.type == "text_delta":
            if shape and shape[-1].startswith("text "):
                shape[-1] += event.delta
            else:
                shape.append(f"text {event.delta}")
        elif event.type == "steer_read":
            shape.append(f"read {event.count}")
        elif event.type in ("tool_call", "tool_result", "turn_end"):
            shape.append(event.type)
    return shape


async def _typed_during(
    call: int, turns: list[MockTurn], tmp_path: Path, *texts: str, cut_off: int = 0
) -> tuple[list[str], AgentLoop]:
    holder: dict[str, CodingRun] = {}

    def type_it(number: int) -> None:
        if number == call:
            for text in texts:
                assert holder["run"].steer(text)

    loop = _loop(_Scripted(turns, on_call=type_it, cut_off=cut_off), tmp_path)
    holder["run"] = CodingRun(loop)
    events = [event async for event in holder["run"].turns("start")]
    return _shape(events), loop


@pytest.mark.asyncio
async def test_an_answer_is_finished_before_a_message_typed_during_it_is_read(
    tmp_path: Path,
) -> None:
    shape, _ = await _typed_during(
        1,
        [MockTurn(text="The whole answer."), MockTurn(text="The reply.")],
        tmp_path,
        "one more thing",
        "and this",
    )

    assert shape == ["text The whole answer.", "read 2", "text The reply.", "turn_end"]


@pytest.mark.asyncio
async def test_typed_during_a_step_it_is_read_after_its_results(tmp_path: Path) -> None:
    shape, _ = await _typed_during(
        1, [_call(), MockTurn(text="Done.")], tmp_path, "wait"
    )

    assert shape == ["tool_call", "tool_result", "read 1", "text Done.", "turn_end"]


@pytest.mark.asyncio
async def test_an_answer_cut_off_at_the_limit_is_finished_first(tmp_path: Path) -> None:
    # Flow asks the model to go on from where the output limit cut it. The message
    # was read by that very request, so it stood in the middle of the answer.
    shape, loop = await _typed_during(
        1,
        [
            MockTurn(text="First half, "),
            MockTurn(text="second half."),
            MockTurn(text="The reply."),
        ],
        tmp_path,
        "one more thing",
        cut_off=1,
    )

    assert shape == [
        "text First half, second half.",
        "read 1",
        "text The reply.",
        "turn_end",
    ]
    assert [(m.role, m.content) for m in loop.history if m.role != "system"] == [
        ("user", "start"),
        ("assistant", "First half, second half."),
        ("user", "one more thing"),
        ("assistant", "The reply."),
    ]


@pytest.mark.asyncio
async def test_nothing_is_said_when_nothing_was_typed(tmp_path: Path) -> None:
    shape, _ = await _typed_during(9, [_call(), MockTurn(text="Done.")], tmp_path)

    assert shape == ["tool_call", "tool_result", "text Done.", "turn_end"]
