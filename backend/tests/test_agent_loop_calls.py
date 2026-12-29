"""What the agent loop asks of a model beyond the conversation itself."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, ClassVar

import pytest

from app.agent.events import ToolCall
from app.agent.loop import AgentLoop
from app.llm.base import CompletionRequest, StreamEvent
from app.llm.mock_client import MockLLMClient, MockTurn
from app.tools.base import (
    ApprovalDecision,
    ApprovalRequest,
    Tool,
    ToolContext,
    ToolResult,
)
from app.tools.registry import ToolRegistry
from app.usage import CallModel, ModelCallRecord


class _Recording(MockLLMClient):
    """Remembers every request it was sent."""

    def __init__(self, turns: list[MockTurn]) -> None:
        super().__init__(turns)
        self.requests: list[CompletionRequest] = []

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        async for event in super().stream(request):
            yield event


async def test_a_title_request_leaves_room_for_a_model_that_thinks_first() -> None:
    # B-072. A title was asked for in 24 tokens. A model that thinks before it
    # answers spent all of them thinking, so no title was ever written.
    model = _Recording([MockTurn(text="Greeting the user")])
    loop = AgentLoop(model, ToolRegistry(), "You are helpful.")

    title = await loop.suggest_title("Say hello", "Hello!")

    assert title == "Greeting the user"
    assert model.requests[0].max_tokens == 1_024


@pytest.mark.parametrize(
    ("written", "shown"),
    [
        ("**Fix** the cart total", "Fix the cart total"),
        ("Fix `Cart.total()` for two mugs", "Fix Cart.total() for two mugs"),
        ("## **Fix `total()`** today.", "Fix total() today"),
        ("Why __init__ takes **kwargs", "Why __init__ takes **kwargs"),
    ],
)
async def test_a_title_is_plain_text(written: str, shown: str) -> None:
    # The list and the top bar show a title as it is, marks and all.
    loop = AgentLoop(_Recording([MockTurn(text=written)]), ToolRegistry(), "")

    assert await loop.suggest_title("The total is wrong", "Fixed.") == shown


# -- what a failed tool call tells the model (B-076) ----------------------------


class _Act(Tool):
    name = "act"
    description = "Does something."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
    }

    def __init__(self, outcome: ToolResult | None = None) -> None:
        self.calls = 0
        self.outcome = outcome or ToolResult.success("done")

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.calls += 1
        return self.outcome


def _calls_act_then_answers() -> MockLLMClient:
    return MockLLMClient(
        [
            MockTurn(tool_calls=[ToolCall(id="call-1", name="act", arguments="{}")]),
            MockTurn(text="Finished."),
        ]
    )


async def _observation(registry: ToolRegistry) -> str:
    loop = AgentLoop(_calls_act_then_answers(), registry, "You are helpful.")
    async for _event in loop.run_turn("Go."):
        pass
    [tool] = [message for message in loop.history if message.role == "tool"]
    return str(tool.content)


def _registry(
    tool: Tool,
    *,
    permissions: dict[str, str] | None = None,
    answer: ApprovalDecision | None = None,
) -> ToolRegistry:
    async def approve(_request: ApprovalRequest) -> ApprovalDecision:
        return answer or ApprovalDecision.reject()

    registry = ToolRegistry(ToolContext(approve=approve))
    registry.register(tool)
    registry.configure_runtime(session_id=None, tool_permissions=permissions or {})
    return registry


async def test_a_denied_tool_is_not_to_be_called_again() -> None:
    # The model used to be told to fix the arguments and call it again.
    seen = await _observation(_registry(_Act(), permissions={"act": "deny"}))

    assert "set to Deny" in seen
    assert "Do not call it again" in seen
    assert "schema" not in seen


async def test_a_rejected_call_is_not_to_be_repeated_unchanged() -> None:
    seen = await _observation(_registry(_Act(), permissions={"act": "ask"}))

    assert "The user declined this action" in seen
    assert "schema" not in seen


async def test_an_unanswered_approval_is_not_to_be_repeated_unchanged() -> None:
    seen = await _observation(
        _registry(
            _Act(),
            permissions={"act": "ask"},
            answer=ApprovalDecision(approved=False, timed_out=True),
        )
    )

    assert "did not finish in time" in seen


async def test_a_failure_while_running_asks_for_a_corrected_call() -> None:
    seen = await _observation(_registry(_Act(ToolResult.failure("disk full"))))

    assert seen.startswith("ERROR: disk full")
    assert "Correct the call and try again, or choose a different tool." in seen


async def test_a_command_that_reports_failure_is_news_not_a_bad_call() -> None:
    seen = await _observation(
        _registry(_Act(ToolResult.reported("tests exited with code 1\n2 failed", 1)))
    )

    assert seen.startswith("tests exited with code 1")
    assert "ERROR" not in seen
    assert "Correct the call" not in seen
    assert "change the code or the command" in seen


async def test_a_command_the_shell_could_not_start_is_a_bad_call() -> None:
    for code in (126, 127):
        assert not ToolResult.reported("sh: nope: not found", code).ran
    assert ToolResult.reported("2 failed", 1).ran
    assert ToolResult.reported("killed", None).ran


async def _rounds_of(result: ToolResult, rounds: int) -> tuple[list[str], int]:
    tool = _Act(result)
    turns = [
        MockTurn(
            tool_calls=[ToolCall(id=f"call-{n}", name="act", arguments=f'{{"n":{n}}}')]
        )
        for n in range(rounds)
    ]
    loop = AgentLoop(
        MockLLMClient([*turns, MockTurn(text="Fixed.")]),
        _registry(tool),
        "You are helpful.",
    )
    errors = [
        event.message async for event in loop.run_turn("Go.") if event.type == "error"
    ]
    return errors, tool.calls


async def test_failing_tests_do_not_stop_the_run_that_is_fixing_them() -> None:
    # B-164. One run in six in the first evaluation ended this way, on the very
    # output it needed.
    errors, calls = await _rounds_of(
        ToolResult.reported("tests exited with code 1\n2 failed", 1), 6
    )

    assert errors == []
    assert calls == 6


async def test_calls_that_never_work_still_stop_the_run() -> None:
    errors, calls = await _rounds_of(ToolResult.failure("no such tool setting"), 6)

    assert errors == ["Stopped after 4 rounds in which every tool call failed."]
    assert calls == 4


async def test_the_breaker_does_not_blame_the_model_for_refused_calls() -> None:
    loop = AgentLoop(
        _calls_act_then_answers(),
        _registry(_Act(), permissions={"act": "deny"}),
        "You are helpful.",
        max_consecutive_tool_errors=1,
    )

    errors = [
        (event.message, event.code)
        async for event in loop.run_turn("Go.")
        if event.type == "error"
    ]

    # Its own code (B-206): as run_error it was shown as a provider failure.
    assert errors == [
        ("Stopped after 1 round in which every tool call failed.", "run_tools_failed")
    ]


# -- what each model call is booked as (B-078) ---------------------------------


async def test_titles_compaction_and_workers_are_booked_as_themselves() -> None:
    records: list[ModelCallRecord] = []

    async def record(item: ModelCallRecord) -> None:
        records.append(item)

    main = MockLLMClient([MockTurn(text="An answer.")])
    compactor = MockLLMClient([MockTurn(text="A summary.")])
    loop = AgentLoop(main, ToolRegistry(), "You are helpful.")
    loop.configure_context("unknown", compaction_llm=compactor)
    loop.configure_accounting(CallModel(), CallModel(), record)
    async for _event in loop.run_turn("Hello."):
        pass
    await loop.suggest_title("Hello.", "An answer.")
    await loop._summarize_context("older turns", None)

    worker = AgentLoop(
        MockLLMClient([MockTurn(text="Notes.")]),
        ToolRegistry(),
        "You research.",
        call_purpose="worker",
    )
    worker.configure_accounting(CallModel(), None, record)
    async for _event in worker.run_turn("Find out."):
        pass

    assert [item.purpose for item in records] == [
        "conversation",
        "title",
        "compaction",
        "worker",
    ]
