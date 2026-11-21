"""Golden traces of the agent loop (Flow 3.0, plan Phase 1, step 1).

Before the loop moves onto the new harness core (docs/v3/PLAN.md, D1), these
record what it does today, path by path: the events it yields, the history it
keeps and every request it sends the model. Each later step of the move must
leave every trace identical; a trace changes only by a decision recorded in
the plan, and is then rewritten on purpose:

    FLOW_UPDATE_GOLDEN=1 python -m pytest tests/test_loop_golden.py

Durations are left out (they are the machine's, not the loop's). Everything
else, token estimates included, is deterministic.

The project checks after a coding turn (verification rounds) run real commands
on files, so their paths differ per run; test_coding_run and
test_verification_scope pin them instead.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any, ClassVar

import pytest

from app.agent.budget import Budget
from app.agent.cancel import CancelToken
from app.agent.coding_run import CodingRun
from app.agent.content import content_text
from app.agent.events import AgentEvent, ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.agent.plan import PlanStore
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StopReason,
    StreamDone,
    StreamEvent,
    StreamReasoningDelta,
    StreamTextDelta,
)
from app.search.base import SearchFilters, SearchResult
from app.tools.base import (
    ApprovalDecision,
    ApprovalRequest,
    Tool,
    ToolContext,
    ToolResult,
    WebBudget,
)
from app.tools.plan import PlanTool
from app.tools.registry import ToolRegistry
from app.tools.research.web_search import WebSearchTool

GOLDEN = Path(__file__).parent / "golden" / "loop"
UPDATE = os.environ.get("FLOW_UPDATE_GOLDEN") == "1"


# ---- the scripted model ------------------------------------------------------


@dataclasses.dataclass
class Reply:
    """One scripted model reply."""

    text: str | None = None
    calls: tuple[tuple[str, str, str], ...] = ()
    stop: StopReason | None = None
    reasoning: str | None = None
    error: str | None = None


class Scripted:
    """Answers each request with the next reply, and keeps every request."""

    name = "scripted"

    def __init__(
        self,
        replies: list[Reply],
        on_call: Callable[[int], None] | None = None,
    ) -> None:
        self.replies = list(replies)
        self.requests: list[CompletionRequest] = []
        self.on_call = on_call

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        if self.on_call is not None:
            self.on_call(len(self.requests))
        reply = self.replies.pop(0)
        if reply.reasoning:
            yield StreamReasoningDelta(delta=reply.reasoning)
        if reply.text and not reply.calls:
            words = reply.text.split(" ")
            for index, word in enumerate(words):
                yield StreamTextDelta(
                    delta=word if index == len(words) - 1 else word + " "
                )
        calls = [ToolCall(i, n, a) for i, n, a in reply.calls]
        stop: StopReason = reply.stop or (
            "error" if reply.error else "tool_calls" if calls else "end_turn"
        )
        yield StreamDone(
            CompletionResult(
                message=ChatMessage(
                    role="assistant", content=reply.text, tool_calls=calls
                ),
                stop_reason=stop,
                error=reply.error,
                error_code="provider_http_error" if reply.error else None,
                error_kind="server" if reply.error else None,
            )
        )


def _call(call_id: str, name: str, **arguments: Any) -> Reply:
    return Reply(calls=((call_id, name, json.dumps(arguments, sort_keys=True)),))


# ---- tools -------------------------------------------------------------------


class Lookup(Tool):
    name = "lookup"
    description = "Look a word up."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"word": {"type": "string"}},
        "required": ["word"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success(f"{args['word']}: a word")


class Broken(Tool):
    """Fails every time, each time differently (so it is no loop)."""

    name = "broken"
    description = "Always fails."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"n": {"type": "integer"}},
        "required": ["n"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.failure(f"failure number {args['n']}")


class FailingEdit(Tool):
    """An edit that never lands, failing the same way (a loop)."""

    name = "edit_file"
    description = "Edit a file."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "file_path": {"type": "string"},
            "old_string": {"type": "string"},
            "new_string": {"type": "string"},
        },
        "required": ["file_path", "old_string", "new_string"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.failure("old_string not found in a.py")


class Waits(Tool):
    """Presses Stop itself, then waits: Stop must win."""

    name = "waits"
    description = "Waits."
    parameters: ClassVar[dict[str, object]] = {"type": "object", "properties": {}}

    def __init__(self, token: CancelToken) -> None:
        self.token = token

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        self.token.cancel()
        await asyncio.sleep(30)
        return ToolResult.success("never")


class ReadFile(Tool):
    """A read that may run alongside others (by its name)."""

    name = "read_file"
    description = "Read a file."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"file_path": {"type": "string"}},
        "required": ["file_path"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return ToolResult.success(f"contents of {args['file_path']}")


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


class SlowSearch:
    name = "slow"

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.queries = 0

    async def search(
        self,
        query: str,
        *,
        max_results: int = 5,
        filters: SearchFilters | None = None,
    ) -> list[SearchResult]:
        self.queries += 1
        self.clock.now += 20
        return [SearchResult("A page", f"https://example.org/{self.queries}", "x")]


def _loop(
    model: Scripted,
    *tools: Tool,
    ctx: ToolContext | None = None,
    budget: Budget | None = None,
    plan: PlanStore | None = None,
    history: list[ChatMessage] | None = None,
) -> AgentLoop:
    registry = ToolRegistry(ctx or ToolContext(plan=plan))
    for tool in tools:
        registry.register(tool)
    return AgentLoop(
        model,
        registry,
        "You are a test agent.",
        budget=budget,
        plan=plan,
        initial_history=history,
    )


# ---- the trace ---------------------------------------------------------------


def _message(message: ChatMessage) -> dict[str, Any]:
    return {
        "role": message.role,
        "content": content_text(message.content),
        "tool_calls": [[c.id, c.name, c.arguments] for c in message.tool_calls],
        "tool_call_id": message.tool_call_id,
        "name": message.name,
        "incomplete": message.incomplete,
        "error_code": message.error_code,
        "display_reasoning": message.display_reasoning,
    }


def _tool_name(schema: dict[str, Any]) -> str:
    function = schema.get("function")
    if isinstance(function, dict) and "name" in function:
        return str(function["name"])
    return str(schema.get("name"))


def _request(request: CompletionRequest) -> dict[str, Any]:
    return {
        "messages": [_message(m) for m in request.messages],
        "tools": [_tool_name(schema) for schema in request.tools],
        "max_tokens": request.max_tokens,
    }


def _event(event: AgentEvent) -> dict[str, Any]:
    data = dataclasses.asdict(event)
    data.pop("duration_ms", None)
    # A tool's UI details (3.0) are in none of these traces.
    if data.get("details", "") is None:
        data.pop("details")
    return data


def _trace(
    events: list[AgentEvent], loop: AgentLoop, model: Scripted
) -> dict[str, Any]:
    return {
        "events": [_event(e) for e in events],
        "history": [_message(m) for m in loop.history],
        "requests": [_request(r) for r in model.requests],
        "left_unsent": len(model.replies),
    }


def _check(name: str, trace: dict[str, Any]) -> None:
    path = GOLDEN / f"{name}.json"
    text = json.dumps(trace, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
    if UPDATE or not path.exists():
        if not UPDATE:
            pytest.fail(
                f"no golden trace {path.name}; record it with FLOW_UPDATE_GOLDEN=1"
            )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(text)


async def _run(loop: AgentLoop, prompt: str = "go", **kwargs: Any) -> list[AgentEvent]:
    return [event async for event in loop.run_turn(prompt, **kwargs)]


# ---- the paths ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_tool_then_an_answer() -> None:
    model = Scripted([_call("1", "lookup", word="flow"), Reply(text="It is a word.")])
    loop = _loop(model, Lookup())
    _check("tool_then_answer", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_a_call_repeated_unchanged() -> None:
    model = Scripted(
        [
            _call("1", "lookup", word="flow"),
            _call("2", "lookup", word="flow"),
            _call("3", "lookup", word="flow"),
            Reply(text="Done."),
        ]
    )
    loop = _loop(model, Lookup())
    _check("repeat_guard", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_an_answer_cut_off_and_continued() -> None:
    model = Scripted(
        [
            Reply(text="The capital of France is", stop="max_tokens"),
            Reply(text="Paris."),
        ]
    )
    loop = _loop(model, Lookup())
    _check("cut_off_continued", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_an_empty_reply_asked_again() -> None:
    model = Scripted([Reply(text=""), Reply(text="Here it is.")])
    loop = _loop(model, Lookup())
    _check("empty_retry", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_two_empty_replies() -> None:
    model = Scripted([Reply(text=""), Reply(text="  ")])
    loop = _loop(model, Lookup())
    _check("empty_twice", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_an_unknown_tool_and_bad_arguments() -> None:
    model = Scripted(
        [
            Reply(calls=(("1", "lookp", '{"word": "flow"}'),)),
            Reply(calls=(("2", "lookup", '{"wrd": 1}'),)),
            Reply(calls=(("3", "lookup", "not json"),)),
            Reply(text="Sorry."),
        ]
    )
    loop = _loop(model, Lookup())
    _check("unknown_and_bad_args", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_only_failing_rounds_trip_the_breaker() -> None:
    model = Scripted([_call(str(n), "broken", n=n) for n in range(1, 6)])
    loop = _loop(model, Broken())
    _check("circuit_breaker", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_going_round_in_circles_is_told_then_stopped() -> None:
    # A lookup that works beside each failing edit keeps the circuit breaker
    # out of it: only the stuck detector can end this turn.
    model = Scripted(
        [
            Reply(
                calls=(
                    ("l" + str(n), "lookup", json.dumps({"word": f"w{n}"})),
                    (
                        "e" + str(n),
                        "edit_file",
                        json.dumps(
                            {
                                "file_path": "a.py",
                                "new_string": "y",
                                "old_string": f"x{n}",
                            }
                        ),
                    ),
                )
            )
            for n in range(1, 12)
        ]
    )
    loop = _loop(model, Lookup(), FailingEdit())
    _check("stuck", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_an_approval_denied_then_given() -> None:
    answers = [
        ApprovalDecision(approved=False, note="not that word"),
        ApprovalDecision.approve(),
    ]
    asked: list[dict[str, Any]] = []

    async def answer(request: ApprovalRequest) -> ApprovalDecision:
        asked.append(
            {
                "kind": request.kind,
                "summary": request.summary,
                "id": request.tool_call_id,
            }
        )
        return answers.pop(0)

    ctx = ToolContext(approve=answer, tool_permissions={"lookup": "ask"})
    model = Scripted(
        [
            _call("1", "lookup", word="secret"),
            _call("2", "lookup", word="flow"),
            Reply(text="Done."),
        ]
    )
    loop = _loop(model, Lookup(), ctx=ctx)
    trace = _trace(await _run(loop), loop, model)
    trace["asked"] = asked
    _check("approvals", trace)


@pytest.mark.asyncio
async def test_the_step_budget_ends_the_turn_gracefully() -> None:
    model = Scripted([_call(str(n), "lookup", word=f"w{n}") for n in range(1, 6)])
    loop = _loop(model, Lookup(), budget=Budget(max_turns=2))
    _check("budget_stop", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_stop_while_a_tool_runs() -> None:
    token = CancelToken()
    model = Scripted(
        [
            Reply(calls=(("1", "waits", "{}"), ("2", "lookup", '{"word": "later"}'))),
            Reply(text="never sent"),
        ]
    )
    loop = _loop(model, Waits(token), Lookup())
    _check("stop_mid_tool", _trace(await _run(loop, cancel=token), loop, model))


@pytest.mark.asyncio
async def test_stop_before_the_first_call() -> None:
    token = CancelToken()
    token.cancel()
    model = Scripted([Reply(text="never sent")])
    loop = _loop(model, Lookup())
    _check("stop_before_call", _trace(await _run(loop, cancel=token), loop, model))


@pytest.mark.asyncio
async def test_a_message_typed_while_it_works() -> None:
    holder: dict[str, AgentLoop] = {}

    def type_it(call: int) -> None:
        if call == 1:
            holder["loop"].steer("use the other word")

    model = Scripted(
        [_call("1", "lookup", word="flow"), Reply(text="Done.")], on_call=type_it
    )
    loop = _loop(model, Lookup())
    holder["loop"] = loop
    _check("steering", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_reads_run_together() -> None:
    model = Scripted(
        [
            Reply(
                calls=(
                    ("1", "read_file", '{"file_path": "a.txt"}'),
                    ("2", "read_file", '{"file_path": "b.txt"}'),
                )
            ),
            Reply(text="Both read."),
        ]
    )
    loop = _loop(model, ReadFile())
    _check("parallel_reads", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_the_web_time_runs_out() -> None:
    clock = Clock()
    ctx = ToolContext(
        search_provider=SlowSearch(clock), web_budget=WebBudget(clock=clock)
    )
    model = Scripted(
        [
            _call("1", "web_search", query="one"),
            _call("2", "web_search", query="two"),
            _call("3", "web_search", query="three"),
            Reply(text="Here is what I found."),
        ]
    )
    loop = _loop(model, WebSearchTool(), ctx=ctx)
    _check("web_time_limit", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_the_plan_ticks() -> None:
    plan = PlanStore()
    steps = [{"text": "Look it up", "status": "active"}, {"text": "Answer"}]
    model = Scripted(
        [
            _call("1", "plan", steps=steps),
            _call("2", "lookup", word="flow"),
            Reply(text="Done."),
        ]
    )
    loop = _loop(model, PlanTool(), Lookup(), plan=plan)
    _check("plan_updates", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_thinking_is_kept_beside_the_answer() -> None:
    model = Scripted([Reply(text="Four.", reasoning="Two and two make four.")])
    loop = _loop(model, Lookup())
    _check("reasoning", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_a_provider_error_ends_the_turn() -> None:
    model = Scripted([Reply(error="upstream exploded")])
    loop = _loop(model, Lookup())
    _check("provider_error", _trace(await _run(loop), loop, model))


@pytest.mark.asyncio
async def test_a_long_conversation_is_compacted() -> None:
    history: list[ChatMessage] = []
    for index in range(12):
        history.append(ChatMessage(role="user", content=f"q{index} " + "q" * 2_000))
        history.append(
            ChatMessage(role="assistant", content=f"a{index} " + "a" * 2_000)
        )
    model = Scripted([Reply(text="final answer")])
    loop = _loop(model, Lookup(), budget=Budget(max_tokens=4_096), history=history)
    _check("compaction", _trace(await _run(loop, prompt="and one more"), loop, model))


@pytest.mark.asyncio
async def test_a_second_turn_reuses_the_first() -> None:
    model = Scripted(
        [
            _call("1", "lookup", word="flow"),
            Reply(text="A word."),
            Reply(text="Still a word."),
        ]
    )
    loop = _loop(model, Lookup())
    events = await _run(loop, prompt="first")
    events += await _run(loop, prompt="second")
    _check("two_turns", _trace(events, loop, model))


@pytest.mark.asyncio
async def test_late_steering_becomes_the_next_turn() -> None:
    holder: dict[str, CodingRun] = {}

    def type_it(call: int) -> None:
        if call == 2:
            holder["run"].steer("and also this")

    model = Scripted(
        [
            _call("1", "lookup", word="flow"),
            Reply(text="Done."),
            Reply(text="Did that too."),
        ],
        on_call=type_it,
    )
    loop = _loop(model, Lookup())
    holder["run"] = CodingRun(loop)
    events = [event async for event in holder["run"].turns("start")]
    _check("steering_overflow", _trace(events, loop, model))
