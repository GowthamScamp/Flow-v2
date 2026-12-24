"""Flow's safeguards, as extensions on the harness core's hook points.

Each one used to be a few lines inside the one long loop; each is now a named
piece with its own switch in ``HarnessFlags`` (the evals turn them off one at
a time). Their order in :func:`standard` is the order they act in a round, and
the golden traces (tests/golden/loop) pin it.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import replace

from ..agent.budget import Budget
from ..agent.content import content_text
from ..agent.events import AgentEvent, ChatMessage, ErrorEvent
from ..agent.flags import HarnessFlags
from ..agent.stuck import REPLAN_NUDGE, StuckDetector
from ..llm.base import CompletionRequest
from ..tools.base import ToolResult
from ..tools.code.run_tests import looks_like_test_command
from ..tools.registry import ToolRegistry
from .core import (
    Answer,
    CallState,
    Extension,
    GoOn,
    Stop,
    TurnState,
    display_args,
    ended,
)

#: Tools whose success changes the workspace, so a repeated read or test may
#: now answer differently.
STATE_CHANGING = frozenset(
    {"write_file", "edit_file", "run_command", "run_tests", "git"}
)
#: Tools that may change files without saying which: what they ran could write
#: anything (B-207).
OPAQUE = frozenset({"run_command", "git", "command_status"})
#: Tools that report on something still going on, so the same call is worth
#: making again for as long as its answer moves on.
POLLED = frozenset({"command_status"})

#: How many times an answer cut off by the output limit is continued.
MAX_CONTINUATIONS = 2
CONTINUE_NUDGE = (
    "Your answer was cut off by the output limit. Continue exactly where it "
    "stopped, without repeating anything already written."
)
EMPTY_NUDGE = (
    "Your last reply was empty. Answer the user's last message now, in plain "
    "text, or call a tool if you need one."
)
ANSWER_NOW_NUDGE = (
    "The time for searching the web in this reply is up. Answer the user's "
    "question now from the results above, citing the pages you used, and say "
    "briefly what you could not check."
)

StopEvents = Callable[[str], list[AgentEvent]]


def call_key(name: str, arguments: str | None) -> str:
    """A tool call as the repeat guard compares it: name and arguments, with
    the arguments' key order and spacing ignored."""

    try:
        normalized = json.dumps(json.loads(arguments or "{}"), sort_keys=True)
    except (json.JSONDecodeError, RecursionError):
        normalized = (arguments or "").strip()
    return f"{name}\u0000{normalized}"


def as_check(name: str, arguments: str | None) -> tuple[str | None, bool]:
    """How a call bears on telling files put back as they were (B-207): the check
    it runs, if it runs one, and whether it may have changed files unseen.

    ``run_tests`` is a check. So is ``run_command`` running a test runner and
    nothing else, as small models often do; any other command may have written
    anything.
    """

    if name == "run_tests":
        return call_key(name, arguments), False
    if name == "run_command":
        args = display_args(arguments)
        command = args.get("command")
        if (
            isinstance(command, str)
            and not args.get("background")
            and looks_like_test_command(command.strip())
        ):
            return call_key(name, arguments), False
    return None, name in OPAQUE


def as_plain_text(messages: list[ChatMessage]) -> list[ChatMessage]:
    """The conversation with its tool calls and results written out as text.

    For the requests sent with no tools (the reply's web time is up): a
    provider rejects tool calls in a request that declares no tools, and the
    results must still be in front of the model it asks to answer from them.
    """

    plain: list[ChatMessage] = []
    for message in messages:
        if message.role == "assistant" and message.tool_calls:
            calls = "; ".join(
                f"{call.name}({call.arguments or ''})" for call in message.tool_calls
            )
            text = content_text(message.content).strip()
            plain.append(
                ChatMessage(
                    role="assistant", content=f"{text}\n(Called {calls})".strip()
                )
            )
        elif message.role == "tool":
            plain.append(
                ChatMessage(
                    role="user",
                    content=f"Result of {message.name or 'a tool'}:\n"
                    + content_text(message.content),
                )
            )
        else:
            plain.append(message)
    return plain


class TurnLimits(Extension):
    """The round and context ceilings: a turn ends with a graceful summary."""

    def __init__(self, budget: Budget, graceful_stop: StopEvents) -> None:
        self._budget = budget
        self._graceful_stop = graceful_stop

    def before_round(self, state: TurnState) -> Stop | None:
        if state.index >= state.limit:
            return Stop(self._graceful_stop(f"max turns = {state.limit}"))
        return None

    def check_context(
        self, state: TurnState, input_tokens: int, reserve: int
    ) -> Stop | None:
        if input_tokens + reserve > self._budget.max_tokens:
            return Stop(
                self._graceful_stop(f"max context tokens = {self._budget.max_tokens}")
            )
        return None


class Recovery(Extension):
    """What small models do (B-124, B-125): an answer cut off by the output
    limit is continued, and an empty reply is asked for once more."""

    def __init__(self, enabled: bool) -> None:
        self._enabled = enabled
        self._continuations = 0
        self._empty_retries = 0

    def start_turn(self, state: TurnState) -> None:
        self._continuations = 0
        self._empty_retries = 0

    def finish_turn(self, state: TurnState, answer: Answer) -> GoOn | None:
        if not self._enabled:
            return None
        if (
            answer.stop_reason == "max_tokens"
            and answer.wrote
            and self._continuations < MAX_CONTINUATIONS
        ):
            self._continuations += 1
            return GoOn(CONTINUE_NUDGE, continue_answer=True)
        if answer.empty and self._empty_retries < 1:
            self._empty_retries += 1
            return GoOn(EMPTY_NUDGE)
        return None


async def _refuse_repeat(name: str) -> ToolResult:
    return ToolResult.failure(
        f"{name} was already called twice this turn with these exact arguments, "
        "and nothing has changed since: its result is above. Use it, try "
        "something different, or answer."
    )


class RepeatGuard(Extension):
    """The same call, unchanged, a third time with nothing changed in between
    is not run (B-123): small models loop on it, and the result is above."""

    def __init__(self, enabled: bool) -> None:
        self._enabled = enabled
        self._repeats: dict[str, int] = {}
        #: What a polled call last answered.
        self._answers: dict[str, str | None] = {}

    def start_turn(self, state: TurnState) -> None:
        self._repeats = {}
        self._answers = {}

    def before_tool_call(
        self, state: TurnState, call: CallState
    ) -> Callable[[], Awaitable[ToolResult]] | None:
        key = call_key(call.call.name, call.call.arguments)
        call.repeated = self._enabled and self._repeats.get(key, 0) >= 2
        self._repeats[key] = self._repeats.get(key, 0) + 1
        if not call.repeated:
            return None
        name = call.call.name
        return lambda: _refuse_repeat(name)

    def after_tool_call(self, state: TurnState, call: CallState) -> None:
        if (
            call.result is not None
            and call.result.ok
            and call.call.name in STATE_CHANGING
        ):
            # The workspace changed: the same read or test may now answer
            # differently.
            self._repeats.clear()
        elif (
            call.result is not None
            and call.result.ok
            and call.call.name in POLLED
            and not call.repeated
        ):
            key = call_key(call.call.name, call.call.arguments)
            if self._answers.get(key) != call.result.output:
                self._answers[key] = call.result.output
                self._repeats[key] = 1


class PlanEvents(Extension):
    """The plan checklist, republished after a round that changed it, once the
    whole batch is answered, so it ticks as the agent goes."""

    def __init__(self, events_if_changed: Callable[[], list[AgentEvent]]) -> None:
        self._events_if_changed = events_if_changed

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        return self._events_if_changed()


class WebTimeLimit(Extension):
    """Chat's time on the web per reply (ADR-042): once it is spent, the model
    is asked without tools, so it answers instead of searching again."""

    def __init__(self, tools: ToolRegistry) -> None:
        self._tools = tools

    def prepare_request(
        self, state: TurnState, request: CompletionRequest
    ) -> CompletionRequest:
        if not state.answer_now:
            return request
        return replace(request, messages=as_plain_text(request.messages), tools=[])

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        if not state.answer_now and self._tools.web_budget_spent:
            state.answer_now = True
            state.nudge = ANSWER_NOW_NUDGE
            # Refused web calls are not the model failing at tools.
            state.any_ok = True
        return []


class StuckWatch(Extension):
    """A run going round in circles is told once, then stopped (ADR-052, 061)."""

    def __init__(
        self, tools: ToolRegistry, flags: HarnessFlags, stop_going_round: StopEvents
    ) -> None:
        self._tools = tools
        self._flags = flags
        self._stop_going_round = stop_going_round
        self._detector = StuckDetector()

    def start_turn(self, state: TurnState) -> None:
        self._detector = StuckDetector(
            can_change=any(self._tools.get(name) for name in STATE_CHANGING),
            revisits=self._flags.revisits,
        )

    def after_tool_call(self, state: TurnState, call: CallState) -> None:
        result = call.result
        if result is None:
            return
        name = call.call.name
        check, opaque = as_check(self._tools.resolve_name(name), call.call.arguments)
        self._detector.note_call(
            name,
            repeated=call.repeated,
            ok=result.ok,
            ran=result.ran,
            error=result.error,
            changes_state=name in STATE_CHANGING,
            check=check,
            wrote=result.wrote,
            # A command still running in the background may be writing files.
            opaque=opaque or bool(self._tools.context.background.running()),
        )

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        going_round = (
            self._detector.end_round() if self._flags.stuck_detection else None
        )
        if going_round is None:
            return []
        if self._detector.told_once:
            return Stop(self._stop_going_round(going_round))
        self._detector.told_once = True
        state.nudge = state.nudge or REPLAN_NUDGE.format(problem=going_round)
        return []


class CircuitBreaker(Extension):
    """Rounds in which every call failed, in a row, end the turn."""

    def __init__(self, max_failing_rounds: int) -> None:
        self._max = max_failing_rounds
        self._failing = 0

    def start_turn(self, state: TurnState) -> None:
        self._failing = 0

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        if state.any_ok:
            self._failing = 0
            return []
        self._failing += 1
        if self._failing < self._max:
            return []
        rounds = self._failing
        # Neutral on purpose: the calls may have failed because the user or
        # the settings refused them, not because the model could not write one.
        return Stop(
            ended(
                ErrorEvent(
                    message=(
                        f"Stopped after {rounds} round{'s' if rounds != 1 else ''} "
                        "in which every tool call failed."
                    ),
                    code="run_tools_failed",
                )
            )
        )


def standard(
    *,
    tools: ToolRegistry,
    budget: Budget,
    flags: HarnessFlags,
    max_failing_rounds: int,
    graceful_stop: StopEvents,
    stop_going_round: StopEvents,
    plan_events: Callable[[], list[AgentEvent]],
) -> list[Extension]:
    """Flow's safeguards in the order they act in a round."""

    return [
        TurnLimits(budget, graceful_stop),
        Recovery(flags.recovery),
        RepeatGuard(flags.repeat_guard),
        PlanEvents(plan_events),
        WebTimeLimit(tools),
        StuckWatch(tools, flags, stop_going_round),
        CircuitBreaker(max_failing_rounds),
    ]
