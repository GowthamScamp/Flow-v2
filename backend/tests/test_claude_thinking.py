"""Claude's thinking inside a long turn, through OpenRouter.

Anthropic seals each thought in a signature, ties it to everything said before
it, and counts it as input at its full length however short its text is. A turn
with many tool rounds meets all three: Flow shortens the conversation while it
runs (older screenshots, older context), and the thinking itself fills the
window. The scripted server here keeps the documented rule.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import replace
from functools import partial
from typing import Any, ClassVar

import httpx
import pytest

from app.agent.budget import Budget
from app.agent.content import ImagePart
from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.agent.tokens import TokenCounter
from app.harness.images import ImageWindow
from app.llm.base import CompletionRequest, CompletionResult, StreamEvent
from app.llm.factory import build_provider_client
from app.llm.openrouter_client import OpenRouterClient
from app.settings.models import ProviderCapabilities, ProviderKind, ProviderProfile
from app.tools.base import Tool, ToolContext, ToolResult
from app.tools.registry import ToolRegistry

CLAUDE = "anthropic-claude-v1"
BOUND = {
    "code": 400,
    "message": "Provider returned error",
    "metadata": {"error_type": "invalid_request"},
}


def _sse(*chunks: dict[str, Any]) -> httpx.Response:
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    return httpx.Response(200, content=(body + "data: [DONE]\n\n").encode())


def _says(text: str) -> httpx.Response:
    return _sse({"choices": [{"delta": {"content": text}, "finish_reason": "stop"}]})


def _said(message: dict[str, Any]) -> dict[str, Any]:
    """A message without its cache mark, which is an instruction about it and no
    part of it: one plain text is the same as a list holding that text."""

    content = message.get("content")
    if not isinstance(content, list):
        return message
    parts = [
        {key: value for key, value in part.items() if key != "cache_control"}
        for part in content
    ]
    plain = len(parts) == 1 and parts[0].get("type") == "text"
    return {**message, "content": parts[0]["text"] if plain else parts}


class Claude:
    """Thinks, calls ``look`` for ``rounds`` rounds, then says it is done."""

    def __init__(
        self, rounds: int, *, sealed: int = 4, binds_thinking: bool = False
    ) -> None:
        self.rounds = rounds
        self.sealed = sealed
        self.binds_thinking = binds_thinking
        self.answered = 0
        #: How often each request was refused, in order.
        self.refused: list[str] = []
        self.requests: list[dict[str, Any]] = []
        self._made: dict[str, str] = {}

    def _before(self, messages: list[dict[str, Any]]) -> str:
        """What a thought is tied to: all that was said before it."""

        if self.binds_thinking:
            return json.dumps(messages)
        return json.dumps(
            [
                {
                    key: value
                    for key, value in item.items()
                    if key != "reasoning_details"
                }
                for item in messages
            ]
        )

    async def handle(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        messages = [_said(message) for message in payload["messages"]]
        if "tools" not in payload:
            return _says("A summary.")
        self.requests.append(payload)
        for index, message in enumerate(messages):
            for detail in message.get("reasoning_details") or []:
                if self._made[detail["signature"]] != self._before(messages[:index]):
                    self.refused.append(f"round {self.answered + 1}")
                    return httpx.Response(400, json={"error": BOUND})
        self.answered += 1
        if self.answered > self.rounds:
            return _says("done")
        number = self.answered
        signature = f"S{number}".ljust(self.sealed, "x")
        self._made[signature] = self._before(messages)
        call = {
            "index": 0,
            "id": f"c{number}",
            "function": {"name": "look", "arguments": json.dumps({"at": number})},
        }
        detail = {"type": "reasoning.text", "format": CLAUDE, "index": 0}
        return _sse(
            {"choices": [{"delta": {"reasoning_details": [detail | {"text": "Hm."}]}}]},
            {
                "choices": [
                    {
                        "delta": {
                            "reasoning_details": [detail | {"signature": signature}]
                        }
                    }
                ]
            },
            {
                "choices": [
                    {"delta": {"tool_calls": [call]}, "finish_reason": "tool_calls"}
                ]
            },
        )

    def thoughts(self) -> list[int]:
        """How many messages of each request carried thinking."""

        return [
            sum(1 for item in payload["messages"] if item.get("reasoning_details"))
            for payload in self.requests
        ]


class Look(Tool):
    name = "look"
    description = "Look at something."
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {"at": {"type": "integer"}},
    }

    def __init__(self, *, picture: bool = False, words: int = 2) -> None:
        self.picture, self.words = picture, words

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        seen = ToolResult.success("w " * self.words)
        return replace(seen, images=("img",)) if self.picture else seen


async def _turn(
    server: Claude,
    tool: Look,
    *,
    window: int = 32_768,
    history: list[ChatMessage] | None = None,
) -> tuple[list[Any], AgentLoop]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(server.handle)) as http:
        client = OpenRouterClient(
            api_key="key",
            model="anthropic/claude",
            client=http,
            context_window=window,
            capabilities=ProviderCapabilities(vision=True, tool_calling=True),
        )
        tools = ToolRegistry()
        tools.register(tool)
        loop = AgentLoop(
            client,
            tools,
            "system",
            budget=Budget(max_turns=30, max_tokens=window),
            max_tokens=4_096,
            initial_history=history,
            extensions=[partial(ImageWindow.for_model, small=False)],
        )
        loop.configure_context("openrouter", compaction_llm=client)

        async def resolve(messages: list[ChatMessage]) -> list[ChatMessage]:
            return [
                replace(
                    message,
                    content=[
                        part.model_copy(update={"data": "QUJD"})
                        if isinstance(part, ImagePart)
                        else part
                        for part in message.content
                    ],
                )
                if isinstance(message.content, list)
                else message
                for message in messages
            ]

        loop.set_content_resolver(resolve)
        return [event async for event in loop.run_turn("go")], loop


def _finished(events: list[Any]) -> bool:
    return not [item for item in events if item.type == "error"] and "done" in "".join(
        item.delta for item in events if item.type == "text_delta"
    )


# -- thinking that no longer fits what came before it --------------------------------


async def test_a_task_goes_on_past_its_fourth_screenshot():
    """The fifth request leaves the oldest screenshot out, so the thinking after
    it is refused, and the task used to end there."""

    server = Claude(rounds=10)

    events, _ = await _turn(server, Look(picture=True), window=65_536)

    assert _finished(events)
    # Refused once, and from then on not even tried: every later round leaves
    # another screenshot out.
    assert server.refused == ["round 5"]
    assert server.thoughts() == [0, 1, 2, 3, 4, *[0] * 7]


async def test_a_task_goes_on_after_older_context_was_summarised():
    history: list[ChatMessage] = []
    for number in range(6):
        history += [
            ChatMessage(role="user", content=f"question {number} " + "w " * 1_200),
            ChatMessage(role="assistant", content="answer " + "v " * 1_200),
        ]
    server = Claude(rounds=3)

    events, _ = await _turn(server, Look(words=5_000), history=history)

    assert [item for item in events if item.type == "context_summary"]
    assert _finished(events)
    assert len(server.refused) == 1


async def test_a_new_message_starts_with_thinking_again():
    server = Claude(rounds=5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(server.handle)) as http:
        client = OpenRouterClient(api_key="key", model="anthropic/claude", client=http)
        client._thinking_refused = True
        tools = [{"name": "look", "description": "", "parameters": {}}]
        first = [ChatMessage(role="user", content="go")]
        answer = await _done(client.stream(CompletionRequest(first, tools=tools)))
        then = [
            *first,
            answer.message,
            ChatMessage(role="tool", content="ok", tool_call_id="c1", name="look"),
        ]
        await _done(client.stream(CompletionRequest(then, tools=tools)))

    assert server.thoughts() == [0, 1] and not server.refused


# -- a single request ------------------------------------------------------------------


async def _done(stream: AsyncIterator[StreamEvent]) -> CompletionResult:
    async for event in stream:
        if event.type == "done":
            return event.result
    raise AssertionError("the stream did not end")


def _second_round(form: str = CLAUDE) -> CompletionRequest:
    return CompletionRequest(
        messages=[
            ChatMessage(role="user", content="go"),
            ChatMessage(
                role="assistant",
                tool_calls=[ToolCall(id="c1", name="look", arguments="{}")],
                provider_reasoning="Hm.",
                provider_reasoning_details=[
                    {
                        "type": "reasoning.text",
                        "text": "Hm.",
                        "signature": "S1",
                        "format": form,
                    }
                ],
            ),
            ChatMessage(role="tool", content="ok", tool_call_id="c1", name="look"),
        ],
        tools=[{"name": "look", "description": "", "parameters": {}}],
    )


async def _ask(
    answers: list[httpx.Response], request: CompletionRequest
) -> tuple[CompletionResult, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    async def handle(asked: httpx.Request) -> httpx.Response:
        sent.append(json.loads(asked.content))
        return answers[len(sent) - 1]

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = OpenRouterClient(
            api_key="key", model="m", client=http, max_retries=1, base_backoff=0
        )
        return await _done(client.stream(request)), sent


def _refusal(message: str, status: int = 400, **metadata: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={"error": {"code": status, "message": message, "metadata": metadata}},
    )


async def test_the_second_request_is_the_first_without_the_thinking():
    result, sent = await _ask([_refusal("bound"), _says("ok")], _second_round())

    assert result.error is None and result.message.content == "ok"
    first, second = sent
    assistant = first["messages"][1]
    assert assistant.pop("reasoning_details")
    # Nor as plain text in its place.
    assert "reasoning" not in assistant
    assert first == second


async def test_when_that_does_not_help_the_first_answer_is_shown_and_nothing_more():
    result, sent = await _ask(
        [_refusal("the tool schema is wrong"), _refusal("something else")],
        _second_round(),
    )

    assert len(sent) == 2
    assert "the tool schema is wrong" in (result.error or "")


@pytest.mark.parametrize(
    "refusal",
    [
        _refusal("maximum context length is 200000 tokens"),
        _refusal("Provider returned error", error_type="context_length_exceeded"),
        _refusal("Provider returned error", error_type="content_policy_violation"),
        _refusal("Provider returned error", error_type="max_tokens_exceeded"),
        _refusal("Forbidden", 403, error_type="permission_denied"),
    ],
)
async def test_a_refusal_with_another_cause_is_not_sent_again(refusal):
    request = _second_round()

    result, sent = await _ask([refusal], request)

    assert result.stop_reason == "error" and len(sent) == 1
    assert request.messages[1].provider_reasoning_details


@pytest.mark.parametrize("form", ["google-gemini-v1", "openai-responses-v1", "unknown"])
async def test_other_models_thinking_is_never_taken_away(form):
    """Gemini refuses a tool call whose signature is missing."""

    request = _second_round(form)

    result, sent = await _ask([_refusal("no")], request)

    assert result.stop_reason == "error" and len(sent) == 1
    assert request.messages[1].provider_reasoning_details


async def test_a_busy_provider_is_still_waited_for_after_the_thinking_is_gone():
    result, sent = await _ask(
        [_refusal("bound"), _refusal("busy", 503), _says("ok")], _second_round()
    )

    assert result.error is None and len(sent) == 3
    assert ["reasoning_details" in item["messages"][1] for item in sent] == [
        True,
        False,
        False,
    ]


# -- thinking that fills the window ----------------------------------------------------


@pytest.mark.parametrize("binds_thinking", [False, True])
async def test_thinking_does_not_end_a_long_task(binds_thinking):
    """3,000 tokens of sealed thinking a round fill the default window in ten."""

    server = Claude(rounds=20, sealed=18_000, binds_thinking=binds_thinking)

    events, _ = await _turn(server, Look(words=200))

    assert _finished(events)
    counts = [item.input_tokens for item in events if item.type == "context"]
    assert max(counts) + 4_096 <= 32_768
    # The count is of what is sent: some rounds' thinking, then only the newest's.
    thoughts = server.thoughts()
    assert max(thoughts) >= 4 and thoughts.count(1) >= 2
    # Even where leaving some out is itself noticed, no request is refused twice.
    assert len(server.refused) == len(set(server.refused)) == int(binds_thinking)
    # Nothing was summarised for it: the thinking was all there was to shorten.
    assert not [item for item in events if item.type == "context_summary"]


async def test_the_window_is_the_one_the_conversation_keeps_to():
    profile = ProviderProfile(
        id="p",
        name="OpenRouter",
        kind=ProviderKind.OPENROUTER,
        model="anthropic/claude",
        context_window=200_000,
    )
    client = build_provider_client(profile, api_key="key", context_limit=32_768)
    assert isinstance(client, OpenRouterClient)
    request = _second_round()
    request.messages += request.messages[1:]
    request.messages[3] = _second_round().messages[1]

    assert not client.trim_thinking(request, 20_000)
    assert client.trim_thinking(request, 23_000)

    kept = [bool(item.provider_reasoning_details) for item in request.messages]
    assert kept == [False, False, False, True, False]
    assert not client.trim_thinking(request, 23_000), "nothing more to let go of"
    await client.aclose()


def test_a_sealed_thought_counts_at_its_full_length():
    def tokens(**detail: str) -> int:
        message = _second_round().messages[1]
        message.provider_reasoning_details = [{"type": "reasoning.text", **detail}]
        without = replace(message, provider_reasoning_details=[], provider_reasoning="")
        counter = TokenCounter("openrouter")
        return counter.estimate(CompletionRequest([message])) - counter.estimate(
            CompletionRequest([without])
        )

    assert 2_000 <= tokens(text="", signature="Qk" * 8_000) <= 4_000
    # Not once more for its summary, and a thought in full is its own words.
    assert tokens(text="a word", signature="Qk" * 8_000) == 16_000 // 6
    assert tokens(text="word " * 500, signature="short") == pytest.approx(500, abs=5)


# -- room to think for the summary of older context ----------------------------------


@pytest.mark.parametrize(
    ("capabilities", "limit", "reasoning"),
    [
        (
            ProviderCapabilities(reasoning=True, reasoning_efforts=["low", "high"]),
            4_512,
            {"effort": "low"},
        ),
        (ProviderCapabilities(reasoning=False), 512, None),
    ],
)
async def test_a_model_that_thinks_first_still_writes_the_summary(
    capabilities, limit, reasoning
):
    asked: list[dict[str, Any]] = []
    thinks = 1_000 if capabilities.reasoning else 0

    async def handle(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        asked.append(payload)
        if payload["max_tokens"] <= thinks:
            return _sse({"choices": [{"delta": {}, "finish_reason": "length"}]})
        return _says("## Goal\nCarry on.")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
        client = OpenRouterClient(
            api_key="key", model="m", client=http, capabilities=capabilities
        )
        loop = AgentLoop(client, ToolRegistry(), "system")
        loop.configure_context("openrouter", compaction_llm=client)
        summary, source, _ = await loop._summarize_context("- user: hello", None)

    assert source == "model" and summary.startswith("## Goal")
    [payload] = asked
    assert (payload["max_tokens"], payload.get("reasoning")) == (limit, reasoning)
