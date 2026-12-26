"""The harness core: one user turn, round by round.

A *round* is one model call and the tool calls it asks for (Pi calls it a
turn; Flow keeps "turn" for the user's turn, which ends with exactly one
``TurnEndEvent``). The core owns only the mechanics every round shares:

* Stop is honoured at safe points, where the history is wire-valid;
* what the user typed while the last round ran goes in before the next call;
* the model's stream is forwarded (text, thinking, retries) and its answer
  assembled;
* tool calls are run (reads together when every call in the batch may run
  alongside, otherwise one by one, results always in the order asked), raced
  against Stop, and every call is answered in the history;
* errors become observations the model reads.

Everything that is a *policy* -- budgets, recovery from what small models do,
the repeat guard, stuck detection, the circuit breaker, the web time limit, the
plan checklist -- is an :class:`Extension` on the hook points below, in the
order given. The core knows nothing about files, the web or any tool.

Hook points, in the order a round meets them:

``start_turn``       once, before the first round (reset per-turn state)
``before_round``     before each model call; may end the turn (``Stop``)
``check_context``    once the request's size is known; may end the turn
``prepare_request``  may rewrite the request (e.g. no tools: answer now)
``finish_turn``      the model answered without tools; may refuse the end
                     and send the model back with a nudge (``GoOn``)
``before_tool_call`` may answer a call instead of running it
``after_tool_call``  sees each call's result
``after_round``      after the round's tools; may add events or end the turn

Around the turn, :func:`run_with_follow_ups` is Pi's outer loop. When a pass
(one ``run_turn``) ends, each :data:`FollowUp` is asked in order for more work:
the project's checks first, then what the user typed too late for the last
round. The first message given starts another pass, and the run sends one
``TurnEndEvent`` however many passes it took.

After Pi's agent loop (earendil-works/pi v1.5.2, packages/agent): the shape
and the hook points are its; the code and the policies are Flow's.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from typing import Any

from ..agent.cancel import CancelToken
from ..agent.content import ContentPart, ImagePart, TextPart, content_text
from ..agent.context import fit_observation
from ..agent.events import (
    AgentEvent,
    ChatMessage,
    ErrorEvent,
    ReasoningDeltaEvent,
    RetryEvent,
    StateEvent,
    SteeringReadEvent,
    TextDeltaEvent,
    ToolCall,
    ToolCallEvent,
    ToolResultEvent,
    TurnEndEvent,
    UsageEvent,
)
from ..llm.base import CompletionRequest, CompletionResult, StopReason, StreamEvent
from ..text_safety import StreamedText, well_formed, well_formed_json
from ..tools.base import ToolResult
from ..tools.registry import ToolRegistry

#: Thinking kept beside an answer for the transcript; longer traces are cut.
MAX_DISPLAY_REASONING = 200_000

#: What the model is told after a failed call, by how the call was decided
#: (B-076): a refused call must not invite the model to try it again.
FAILURE_HINTS: dict[str, str] = {
    "denied": (
        "This tool is not permitted here. Do not call it again for this; carry on "
        "without it, or tell the user what it would need."
    ),
    "rejected": (
        "The user declined this action. Do not repeat it unchanged; adjust the "
        "approach or ask the user."
    ),
    "timed_out": "It did not finish in time. Do not repeat it unchanged.",
}
RETRY_HINT = "Correct the call and try again, or choose a different tool."
RAN_HINT = (
    "That is what it reported, so running it again unchanged will report the same. "
    "Read the output, then change the code or the command."
)
EMPTY_ANSWER = (
    "The model returned an empty answer twice. Try again, or turn Think off or "
    "raise the output limit in Settings → Agent."
)

#: Broad transport codes a provider adapter may report; the typed category
#: the adapter also gives says more.
_BROAD_CODES = frozenset(
    {
        "provider_error",
        "provider_http_error",
        "provider_connection_error",
        # Ollama's own "it answered with an error status", as broad as
        # provider_http_error: a 500 is still a server error.
        "ollama_error",
        "run_error",
    }
)
_KIND_CODES = {
    "auth": "provider_authentication_failed",
    "rate_limited": "provider_rate_limited",
    "overloaded": "provider_overloaded",
    "context_length": "provider_context_length",
    "timeout": "provider_timeout",
    "network": "provider_connection_error",
    "server": "provider_server_error",
    "invalid_request": "provider_configuration_error",
    "cancelled": "provider_cancelled",
}


def failure_code(result: CompletionResult) -> str:
    """The error code a failed model call ends the turn with.

    Actionable status and configuration codes are kept; broad transport codes
    are refined by the adapter's typed category rather than by matching prose.
    """

    if result.error_code and result.error_code not in _BROAD_CODES:
        return result.error_code
    return _KIND_CODES.get(
        result.error_kind or "", result.error_code or "provider_error"
    )


def display_args(arguments: str | None) -> dict[str, Any]:
    """A call's arguments for the transcript; {} when they are not JSON."""

    try:
        value = json.loads(arguments) if arguments else {}
    except json.JSONDecodeError:
        return {}
    return well_formed_json(value) if isinstance(value, dict) else {}


#: How a stored message points at an attachment (attachments.REFERENCE_PREFIX).
#: Spelled out here so the core does not import the attachment service, which
#: brings the database and the PDF worker with it; a test keeps the two equal.
ATTACHMENT_REFERENCE = "attachment:"


def tool_content(text: str, images: Sequence[str]) -> str | list[ContentPart]:
    """A tool message's content: its text, then a reference per image it made.

    Without images it is the text itself, exactly as before, so a conversation
    with no screenshots is stored and sent as it always was. The references
    are resolved to bytes only for the request that needs them, or to a note
    for a model that cannot see images (AttachmentService.resolver), which
    also takes each image's real media type from its attachment row.
    """

    if not images:
        return text
    return [
        TextPart(text=text),
        *(ImagePart(path=ATTACHMENT_REFERENCE + image) for image in images),
    ]


def with_images(
    details: dict[str, Any] | None, images: Sequence[str]
) -> dict[str, Any] | None:
    """The details the window gets for a call: the tool's own, plus the images
    it made, so the transcript can fetch and show each one by its id."""

    if not images:
        return details
    return {
        **(details or {}),
        "images": [{"attachment_id": image} for image in images],
    }


# ---- what the hooks share ----------------------------------------------------


@dataclass
class TurnState:
    """One user turn's shared state, read and written by the extensions."""

    #: Model round trips this turn may take.
    limit: int
    #: The round about to run or running, from 0.
    index: int = 0
    #: Sent with the next request only; the history keeps what was said.
    nudge: str | None = None
    #: The next requests go without tools, so the model answers.
    answer_now: bool = False
    #: An answer cut off by the output limit, which the next reply finishes.
    continuing: ChatMessage | None = None
    #: A call in this round worked (or ran and reported, as failing tests do).
    any_ok: bool = False
    #: Every call in this round asked to end the turn (Pi's ``terminate``).
    terminate: bool = False


@dataclass
class CallState:
    """One tool call as the hooks see it."""

    call: ToolCall
    #: The call repeats one already answered, unchanged (the repeat guard's).
    repeated: bool = False
    result: ToolResult | None = None


@dataclass
class Answer:
    """What the model said when it asked for no tools."""

    message: ChatMessage
    stop_reason: StopReason
    #: This reply itself had visible text (before joining a cut-off answer).
    wrote: bool
    #: Nothing to show; the core has taken it out of the history.
    empty: bool


@dataclass
class GoOn:
    """``finish_turn``'s refusal to end: go round again, with ``nudge`` sent once."""

    nudge: str
    #: The next reply finishes this answer, as one message.
    continue_answer: bool = False


@dataclass
class Stop:
    """End the turn with these events (the last is the ``TurnEndEvent``)."""

    events: list[AgentEvent] = field(default_factory=list)


@dataclass
class Fitted:
    """The request's messages once fitted to the context window."""

    messages: list[ChatMessage]
    input_tokens: int
    reserve: int
    events: list[AgentEvent] = field(default_factory=list)


class Extension:
    """A safeguard on the turn's hook points. Every hook is optional."""

    def start_turn(self, state: TurnState) -> None:
        return None

    def before_round(self, state: TurnState) -> Stop | None:
        return None

    def check_context(
        self, state: TurnState, input_tokens: int, reserve: int
    ) -> Stop | None:
        return None

    def prepare_request(
        self, state: TurnState, request: CompletionRequest
    ) -> CompletionRequest:
        return request

    def finish_turn(self, state: TurnState, answer: Answer) -> GoOn | None:
        return None

    def before_tool_call(
        self, state: TurnState, call: CallState
    ) -> Callable[[], Awaitable[ToolResult]] | None:
        return None

    def after_tool_call(self, state: TurnState, call: CallState) -> None:
        return None

    def after_round(self, state: TurnState) -> Stop | list[AgentEvent]:
        return []


@dataclass
class TurnIO:
    """What the core needs from the conversation it runs in.

    ``AgentLoop`` provides it: the durable history, the tools, the model
    stream (which also books the call in the usage ledger), and the context
    and accounting it keeps across turns.
    """

    history: list[ChatMessage]
    tools: ToolRegistry
    #: Text streamed in the current round, sealed as a partial answer on Stop.
    pending_text: list[str]
    take_steering: Callable[[], list[str]]
    #: The history as the next request sends it, before fitting.
    request_history: Callable[[], list[ChatMessage]]
    resolve: Callable[[list[ChatMessage]], Awaitable[list[ChatMessage]]] | None
    fit_context: Callable[[list[ChatMessage], CancelToken | None], Awaitable[Fitted]]
    build_request: Callable[[list[ChatMessage]], CompletionRequest]
    stream: Callable[
        [CompletionRequest, CancelToken | None], AsyncGenerator[StreamEvent, None]
    ]
    usage_event: Callable[[CompletionResult, int], UsageEvent]
    record_partial: Callable[[str], bool]
    stopped: Callable[[], list[AgentEvent]]
    graceful_stop: Callable[[str], list[AgentEvent]]
    on_round: Callable[[int], None]
    #: The context size a tool's observation is fitted to.
    observation_limit: int


def ended(*events: AgentEvent) -> list[AgentEvent]:
    return [*events, StateEvent(state="done"), TurnEndEvent()]


#: Asked once a pass ends, for more work: Pi's follow-up messages. It gets
#: whether the pass ended on an answer (no error, not stopped) and the run's
#: Stop, and returns the next pass's message, or None to let the next one say.
FollowUp = Callable[
    [bool, CancelToken | None], Awaitable[str | list[ContentPart] | None]
]

#: One pass: a whole ``run_turn`` for this message, ending in a TurnEndEvent.
Pass = Callable[[str | list[ContentPart]], AsyncGenerator[AgentEvent, None]]


# ---- the turn ----------------------------------------------------------------


async def run_turn(
    io: TurnIO,
    extensions: Sequence[Extension],
    user_message: str | list[ContentPart],
    *,
    limit: int,
    cancel: CancelToken | None = None,
) -> AsyncGenerator[AgentEvent, None]:
    """Run one user turn; yields its events, ending with one ``TurnEndEvent``."""

    state = TurnState(limit=limit)
    io.history.append(ChatMessage(role="user", content=user_message))
    for extension in extensions:
        extension.start_turn(state)

    for index in range(limit + 1):
        state.index = index
        # Cooperative Stop, before each model call: a safe point where the
        # history is complete and wire-valid (no dangling tool pairing).
        if cancel is not None and cancel.cancelled:
            for event in io.stopped():
                yield event
            return

        # Asked before the next message is taken: at the last step this ends the
        # turn, and what was typed then starts the next pass instead of being
        # added to a turn that is over.
        stop = _first_stop(extension.before_round(state) for extension in extensions)
        if stop is not None:
            for event in stop.events:
                yield event
            return

        # What the user typed while the last round ran. It follows the tool
        # results, so every call in the history is still answered. An answer the
        # output limit cut off is finished first: read in between, the message
        # stood in the middle of it.
        typed = io.take_steering() if state.continuing is None else []
        if typed:
            io.history.extend(ChatMessage(role="user", content=text) for text in typed)
            yield SteeringReadEvent(count=len(typed))
        io.on_round(index + 1)

        outgoing = io.request_history()
        if state.nudge is not None:
            outgoing = [*outgoing, ChatMessage(role="user", content=state.nudge)]
            state.nudge = None
        if io.resolve is not None:
            # Attachments travel by reference; their bytes are read only for
            # the request that needs them, never kept in the history.
            outgoing = await io.resolve(outgoing)
        fitted = await io.fit_context(outgoing, cancel)
        for event in fitted.events:
            yield event
        if cancel is not None and cancel.cancelled:
            for event in io.stopped():
                yield event
            return
        stop = _first_stop(
            extension.check_context(state, fitted.input_tokens, fitted.reserve)
            for extension in extensions
        )
        if stop is not None:
            for event in stop.events:
                yield event
            return

        yield StateEvent(state="calling_model")
        request = io.build_request(fitted.messages)
        for extension in extensions:
            request = extension.prepare_request(state, request)

        io.pending_text.clear()
        reasoning: list[str] = []
        said, thought = StreamedText(), StreamedText()
        result: CompletionResult | None = None
        async with aclosing(io.stream(request, cancel)) as stream:
            async for chunk in stream:
                if chunk.type == "text_delta":
                    delta = said.add(chunk.delta)
                    if chunk.delta and not delta:
                        # Half of a character pair, waiting for the other half.
                        continue
                    io.pending_text.append(delta)
                    yield TextDeltaEvent(delta=delta)
                elif chunk.type == "reasoning_delta":
                    if state.continuing is not None:
                        # Finishing a cut-off answer: thinking shown here
                        # would split on screen the one message it becomes.
                        continue
                    # Shown, but kept out of the answer: thinking belongs to
                    # the turn that produced it, not the conversation (B-041).
                    delta = thought.add(chunk.delta)
                    if chunk.delta and not delta:
                        # Half of a character pair, waiting for the other half.
                        continue
                    reasoning.append(delta)
                    yield ReasoningDeltaEvent(delta=delta)
                elif chunk.type == "retry":
                    yield RetryEvent(
                        attempt=chunk.attempt,
                        max_attempts=chunk.max_attempts,
                        delay_s=chunk.delay_s,
                        reason=chunk.reason,
                    )
                elif chunk.type == "done":
                    result = chunk.result

        if cancel is not None and cancel.cancelled:
            for event in io.stopped():
                yield event
            return
        if result is None:
            io.record_partial("provider_stream_incomplete")
            for event in ended(
                ErrorEvent(
                    message="The provider stream ended without a final response.",
                    code="provider_stream_incomplete",
                )
            ):
                yield event
            return
        if result.stop_reason == "error":
            code = failure_code(result)
            io.record_partial(code)
            for event in ended(
                ErrorEvent(message=result.error or "model request failed", code=code)
            ):
                yield event
            return

        if rest := said.rest():
            io.pending_text.append(rest)
            yield TextDeltaEvent(delta=rest)
        yield io.usage_event(result, fitted.input_tokens)

        assistant = result.message
        if isinstance(assistant.content, str):
            assistant.content = well_formed(assistant.content)
        for call in assistant.tool_calls:
            call.arguments = well_formed(call.arguments)
        text_buffer = "".join(io.pending_text)
        io.pending_text.clear()
        # Fall back to the streamed text if the client didn't set content.
        if assistant.content is None and text_buffer:
            assistant.content = text_buffer
        if reasoning:
            assistant.display_reasoning = "".join(reasoning)[:MAX_DISPLAY_REASONING]
        wrote = bool(content_text(assistant.content).strip())
        if state.continuing is not None and not assistant.tool_calls:
            # The rest of an answer the output limit cut off: it stays one
            # message, in history as on screen.
            state.continuing.content = content_text(
                state.continuing.content
            ) + content_text(assistant.content)
            assistant = state.continuing
        else:
            io.history.append(assistant)
        state.continuing = None

        if result.stop_reason != "tool_calls" or not assistant.tool_calls:
            empty = not content_text(assistant.content).strip()
            if empty:
                # Nothing to show (B-125): small models sometimes spend the
                # whole reply thinking, or answer with whitespace.
                io.history.remove(assistant)
            answer = Answer(assistant, result.stop_reason, wrote, empty)
            go_on = next(
                (
                    outcome
                    for outcome in (
                        extension.finish_turn(state, answer) for extension in extensions
                    )
                    if outcome is not None
                ),
                None,
            )
            if go_on is not None:
                state.nudge = go_on.nudge
                if go_on.continue_answer:
                    state.continuing = assistant
                continue
            for event in ended(
                *(
                    [ErrorEvent(message=EMPTY_ANSWER, code="empty_response")]
                    if empty
                    else []
                )
            ):
                yield event
            return

        state.any_ok = False
        stopped = False
        async for item in _run_calls(
            io, extensions, state, assistant.tool_calls, cancel
        ):
            if isinstance(item, _Stopped):
                stopped = True
                continue
            yield item
        if stopped:
            for event in io.stopped():
                yield event
            return

        for extension in extensions:
            outcome = extension.after_round(state)
            if isinstance(outcome, Stop):
                for event in outcome.events:
                    yield event
                return
            for event in outcome:
                yield event

        if state.terminate:
            # Every call asked to end the turn: no further model call, unless
            # the user typed something for the model to read (as in Pi). After
            # the last step it stays for the next pass, which can still answer.
            waiting = io.take_steering() if index + 1 < limit else []
            if not waiting:
                for event in ended():
                    yield event
                return
            io.history.extend(
                ChatMessage(role="user", content=text) for text in waiting
            )
            yield SteeringReadEvent(count=len(waiting))

    # The before_round budget check ends the turn first; this is a safety net.
    for event in io.graceful_stop(f"max turns = {limit}"):
        yield event


async def run_with_follow_ups(
    one_pass: Pass,
    follow_ups: Sequence[FollowUp],
    message: str | list[ContentPart],
    *,
    cancel: CancelToken | None = None,
) -> AsyncGenerator[AgentEvent, None]:
    """Run passes until no follow-up has more work; one ``TurnEndEvent`` in all.

    Each pass is a turn of its own underneath: a fresh step budget and fresh
    safeguards, as each round of the project's checks had when it was sent as
    a turn (sharing one budget was measured and cost a task, docs/evals/
    2026-11-09). Only the last pass's ``TurnEndEvent`` is sent, after every
    follow-up has been asked, so the audit and the evals see one end per run.
    """

    while True:
        healthy = True
        end = TurnEndEvent()
        async with aclosing(one_pass(message)) as events:
            async for event in events:
                if event.type == "turn_end":
                    healthy = healthy and not event.stopped
                    end = event
                    continue
                if event.type == "error":
                    healthy = False
                yield event
        following: str | list[ContentPart] | None = None
        for follow_up in follow_ups:
            following = await follow_up(healthy, cancel)
            if following is not None:
                break
        if following is None:
            yield end
            return
        message = following


def _first_stop(outcomes: Iterable[Stop | None]) -> Stop | None:
    """The first extension that ends the turn; the rest are not asked."""

    for outcome in outcomes:
        if outcome is not None:
            return outcome
    return None


class _Stopped:
    """Marks that Stop won a tool call; the turn ends after it."""


async def _run_calls(
    io: TurnIO,
    extensions: Sequence[Extension],
    state: TurnState,
    calls: list[ToolCall],
    cancel: CancelToken | None,
) -> AsyncGenerator[AgentEvent | _Stopped, None]:
    """Run one round's calls; every call gets an answer in the history."""

    tools = io.tools
    state.terminate = bool(calls)
    # Reads that need no approval start together: three pages fetched at once
    # take as long as the slowest. Their results are still handed back in the
    # order they were asked.
    early: dict[str, asyncio.Task[ToolResult]] = {}
    if len(calls) > 1 and all(
        tools.runs_alongside(call.name, call.arguments) for call in calls
    ):
        for call in calls:
            yield ToolCallEvent(
                name=call.name, args=display_args(call.arguments), tool_call_id=call.id
            )
            early[call.id] = asyncio.create_task(
                tools.dispatch_alongside(
                    call.name, call.arguments, tool_call_id=call.id
                )
            )
    for call_index, call in enumerate(calls):
        yield StateEvent(state="running_tool")
        started_early = early.pop(call.id, None)
        if started_early is None:
            yield ToolCallEvent(
                name=call.name, args=display_args(call.arguments), tool_call_id=call.id
            )

        current = CallState(call=call)
        answer_instead: Callable[[], Awaitable[ToolResult]] | None = None
        for extension in extensions:
            substitute = extension.before_tool_call(state, current)
            if substitute is not None and answer_instead is None:
                answer_instead = substitute
        if answer_instead is not None and started_early is not None:
            started_early.cancel()
            await asyncio.gather(started_early, return_exceptions=True)
            started_early = None
        dispatch: asyncio.Task[ToolResult] = (
            started_early
            if started_early is not None
            else asyncio.create_task(
                _awaited(answer_instead)
                if answer_instead is not None
                else tools.dispatch(call.name, call.arguments, tool_call_id=call.id)
            )
        )
        cancel_wait = asyncio.create_task(cancel.wait()) if cancel is not None else None
        waiters: set[asyncio.Task[ToolResult] | asyncio.Task[None]] = {dispatch}
        if cancel_wait is not None:
            waiters.add(cancel_wait)
        try:
            done, _ = await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
        except BaseException:
            for waiter in (*waiters, *early.values()):
                waiter.cancel()
            await asyncio.gather(*waiters, *early.values(), return_exceptions=True)
            raise
        if cancel_wait is not None and cancel_wait in done:
            for task in (dispatch, *early.values()):
                task.cancel()
            await asyncio.gather(dispatch, *early.values(), return_exceptions=True)
            # Every requested call is answered with a cancellation, so the
            # provider history stays valid for the next prompt.
            for pending_call in calls[call_index:]:
                summary = "ERROR: cancelled by user before the tool completed"
                yield ToolResultEvent(
                    name=pending_call.name,
                    ok=False,
                    summary=summary,
                    tool_call_id=pending_call.id,
                    decision="rejected",
                    decided_by="user",
                )
                io.history.append(
                    ChatMessage(
                        role="tool",
                        content=summary,
                        tool_call_id=pending_call.id,
                        name=pending_call.name,
                    )
                )
            yield _Stopped()
            return
        if cancel_wait is not None:
            cancel_wait.cancel()
            await asyncio.gather(cancel_wait, return_exceptions=True)

        result = dispatch.result()
        current.result = result
        for extension in extensions:
            extension.after_tool_call(state, current)
        state.terminate = state.terminate and result.terminate

        if result.ok:
            state.any_ok = True
            summary = result.output or "(no output)"
        elif result.ran:
            # Failing tests while fixing them are the work going as it should:
            # counting them as failed calls stopped one run in six.
            state.any_ok = True
            summary = f"{result.error}\n{RAN_HINT}"
        else:
            hint = FAILURE_HINTS.get(result.decision, RETRY_HINT)
            summary = f"ERROR: {result.error}\n{hint}"
        yield ToolResultEvent(
            name=call.name,
            ok=result.ok,
            summary=summary,
            tool_call_id=call.id,
            duration_ms=result.duration_ms,
            decision=result.decision,
            decided_by=result.decided_by,
            details=with_images(result.details, result.images),
        )
        # Pairing invariant: this tool message immediately follows the
        # assistant message that requested it. A screenshot rides along even
        # when the call failed: it shows the state the failure left.
        io.history.append(
            ChatMessage(
                role="tool",
                content=tool_content(
                    fit_observation(summary, io.observation_limit), result.images
                ),
                tool_call_id=call.id,
                name=call.name,
            )
        )


async def _awaited(make: Callable[[], Awaitable[ToolResult]]) -> ToolResult:
    return await make()
