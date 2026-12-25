"""Every adapter surfaces reasoning, and none of it reaches the answer.

Three providers expose chain of thought three different ways, and before this
all three were dropped on the floor: OpenRouter's "reasoning", DeepSeek/vLLM's
"reasoning_content", Ollama's "message.thinking", and the inline <think> block
a raw endpoint has no other way to send.

The invariant every test here shares: reasoning never lands in
CompletionResult.message.content. Provider-native metadata can accompany an
assistant tool call for the active run, but it is cleared before durable or
later-turn history is used.
"""

from __future__ import annotations

import json
from dataclasses import replace

import httpx
import pytest

from app.agent.events import ChatMessage, ToolCall
from app.agent.loop import AgentLoop
from app.agent.tokens import TokenCounter
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamReasoningDelta,
    StreamTextDelta,
)
from app.llm.controls import ReasoningOptions
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.reasoning import ReasoningDetails
from app.settings.models import ProviderKind
from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry
from app.usage import CallModel, ModelCallRecord


def _sse(chunks: list[dict]) -> bytes:
    body = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks)
    return (body + "data: [DONE]\n\n").encode()


def _delta(**fields) -> dict:
    return {"choices": [{"index": 0, "delta": fields}]}


def _stop() -> dict:
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}


async def _collect(client, request):
    return [event async for event in client.stream(request)]


def _texts(events, kind: str) -> str:
    return "".join(e.delta for e in events if e.type == kind)


def _result(events):
    return next(e.result for e in events if e.type == "done")


def _ndjson(lines: list[dict]) -> bytes:
    return "\n".join(json.dumps(line) for line in lines).encode()


REQUEST = CompletionRequest(messages=[ChatMessage(role="user", content="hi")])


def _openai(http: httpx.AsyncClient) -> OpenAICompatibleClient:
    return OpenAICompatibleClient(
        api_key="k",
        model="m",
        client=http,
        max_retries=0,
        provider_kind=ProviderKind.VLLM,
        provider_name="vLLM",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["reasoning_content", "reasoning"])
async def test_openai_compatible_surfaces_the_dedicated_reasoning_field(field: str):
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                [
                    _delta(**{field: "weighing "}),
                    _delta(**{field: "options"}),
                    _delta(content="The answer."),
                    _stop(),
                ]
            ),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(_openai(http), REQUEST)

    assert _texts(events, "reasoning_delta") == "weighing options"
    assert _texts(events, "text_delta") == "The answer."
    # The load-bearing assertion: reasoning is not visible assistant content.
    assert _result(events).message.content == "The answer."


@pytest.mark.asyncio
async def test_openrouter_structured_reasoning_is_deduplicated_and_retained():
    details = [
        {
            "type": "reasoning.text",
            "text": "structured duplicate",
            "signature": "signed-value",
        },
        {"type": "reasoning.summary", "summary": "concise summary"},
        {"type": "reasoning.encrypted", "data": "private-ciphertext"},
    ]

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                [
                    _delta(reasoning="plain reasoning", reasoning_details=details),
                    _delta(
                        reasoning_details=[
                            {"type": "reasoning.summary", "summary": "visible fallback"}
                        ]
                    ),
                    _delta(content="Answer"),
                    _stop(),
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(_openai(http), REQUEST)

    # A plain field and structured text in the same delta describe the same
    # tokens; only the plain representation is displayed for that chunk.
    assert _texts(events, "reasoning_delta") == "plain reasoningvisible fallback"
    assert "private-ciphertext" not in _texts(events, "reasoning_delta")
    message = _result(events).message
    assert message.provider_reasoning == "plain reasoningvisible fallback"
    assert message.provider_reasoning_details == [
        *details,
        {"type": "reasoning.summary", "summary": "visible fallback"},
    ]


@pytest.mark.asyncio
async def test_openai_compatible_splits_an_inline_think_block():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                [
                    _delta(content="<think>step "),
                    _delta(content="one</think>Visible"),
                    _stop(),
                ]
            ),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(_openai(http), REQUEST)

    assert _texts(events, "reasoning_delta") == "step one"
    assert _result(events).message.content == "Visible"


@pytest.mark.asyncio
async def test_openai_compatible_reads_provider_reported_reasoning_tokens():
    async def handler(_request: httpx.Request) -> httpx.Response:
        final = _stop()
        final["usage"] = {
            "prompt_tokens": 10,
            "completion_tokens": 40,
            "total_tokens": 50,
            "completion_tokens_details": {"reasoning_tokens": 33},
        }
        return httpx.Response(
            200,
            content=_sse([_delta(content="ok"), final]),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(_openai(http), REQUEST)

    assert _result(events).usage.reasoning_tokens == 33


@pytest.mark.asyncio
async def test_usage_without_a_reasoning_split_stays_none():
    """None, not 0 -- "not reported" and "thought for nothing" are different."""

    async def handler(_request: httpx.Request) -> httpx.Response:
        final = _stop()
        final["usage"] = {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}
        return httpx.Response(
            200,
            content=_sse([_delta(content="ok"), final]),
            headers={"content-type": "text/event-stream"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(_openai(http), REQUEST)

    assert _result(events).usage.reasoning_tokens is None


@pytest.mark.asyncio
async def test_ollama_surfaces_the_thinking_field():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_ndjson(
                [
                    {
                        "message": {"role": "assistant", "thinking": "let me "},
                        "done": False,
                    },
                    {
                        "message": {"role": "assistant", "thinking": "check"},
                        "done": False,
                    },
                    {
                        "message": {"role": "assistant", "content": "Done."},
                        "done": False,
                    },
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "eval_count": 5,
                    },
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        events = await _collect(client, REQUEST)

    assert _texts(events, "reasoning_delta") == "let me check"
    assert _result(events).message.content == "Done."


@pytest.mark.asyncio
async def test_ollama_splits_an_inline_think_block_from_an_older_model():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_ndjson(
                [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "<think>hmm</think>Answer",
                        },
                        "done": False,
                    },
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "eval_count": 5,
                    },
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        events = await _collect(client, REQUEST)

    assert _texts(events, "reasoning_delta") == "hmm"
    assert _result(events).message.content == "Answer"


@pytest.mark.asyncio
async def test_ollama_asks_for_thinking_only_from_a_capable_model():
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            content=_ndjson(
                [
                    {
                        "message": {"role": "assistant", "content": "ok"},
                        "done": True,
                        "eval_count": 1,
                    }
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        capable = OllamaClient(
            model="qwen3:8b", client=http, max_retries=0, supports_reasoning=True
        )
        await _collect(capable, REQUEST)
        plain = OllamaClient(model="llama3:8b", client=http, max_retries=0)
        await _collect(plain, REQUEST)
        everywhere = OllamaClient(
            model="qwen3:8b",
            client=http,
            max_retries=0,
            supports_reasoning=True,
            think_by_default=True,
        )
        await _collect(everywhere, REQUEST)
        await _collect(capable, replace(REQUEST, reasoning=ReasoningOptions()))

    # Off by default (ADR-036): on a CPU the thinking is most of the wait.
    assert seen[0]["think"] is False
    # Ollama rejects the flag outright on a model without the capability, so an
    # unknown or absent capability must not send it speculatively.
    assert "think" not in seen[1]
    # On when the user wants it everywhere, or the conversation asks for it.
    assert seen[2]["think"] is True
    assert seen[3]["think"] is True


@pytest.mark.asyncio
async def test_agent_discards_provider_reasoning_when_the_user_turn_ends():
    class ReasoningClient:
        async def stream(self, _request):
            yield StreamReasoningDelta(delta="temporary thought")
            yield StreamDone(
                result=CompletionResult(
                    message=ChatMessage(
                        role="assistant",
                        content="answer",
                        provider_reasoning="temporary thought",
                        provider_reasoning_details=[
                            {"type": "reasoning.text", "text": "temporary thought"}
                        ],
                    ),
                    stop_reason="end_turn",
                )
            )

    loop = AgentLoop(
        ReasoningClient(),
        ToolRegistry(ToolContext()),
        "system",
    )
    _ = [event async for event in loop.run_turn("question")]

    assert all(message.provider_reasoning is None for message in loop.history)
    assert all(not message.provider_reasoning_details for message in loop.history)


@pytest.mark.asyncio
async def test_agent_preserves_provider_reasoning_during_a_tool_round_trip():
    class TwoRoundClient:
        calls = 0

        async def stream(self, request):
            self.calls += 1
            if self.calls == 1:
                yield StreamReasoningDelta(delta="need the echo tool")
                yield StreamDone(
                    result=CompletionResult(
                        message=ChatMessage(
                            role="assistant",
                            tool_calls=[
                                ToolCall(
                                    id="echo-1",
                                    name="echo",
                                    arguments='{"text":"hello"}',
                                )
                            ],
                            provider_reasoning="need the echo tool",
                            provider_reasoning_details=[
                                {
                                    "type": "reasoning.text",
                                    "text": "need the echo tool",
                                }
                            ],
                        ),
                        stop_reason="tool_calls",
                    )
                )
                return

            assistant = next(
                message
                for message in request.messages
                if message.role == "assistant" and message.tool_calls
            )
            assert assistant.provider_reasoning == "need the echo tool"
            assert assistant.provider_reasoning_details[0]["type"] == "reasoning.text"
            assert any(message.role == "tool" for message in request.messages)
            yield StreamTextDelta(delta="done")
            yield StreamDone(
                result=CompletionResult(
                    message=ChatMessage(role="assistant", content="done"),
                    stop_reason="end_turn",
                )
            )

    client = TwoRoundClient()
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    loop = AgentLoop(client, registry, "system")

    events = [event async for event in loop.run_turn("echo hello")]

    assert client.calls == 2
    assert (
        "".join(event.delta for event in events if event.type == "text_delta") == "done"
    )
    assert all(message.provider_reasoning is None for message in loop.history)
    assert all(not message.provider_reasoning_details for message in loop.history)


# -- thinking that arrives in fragments (OpenRouter) ----------------------------


def _fragment(text: str | None = None, **fields) -> dict:
    detail = {"type": "reasoning.text", "format": "unknown", "index": 0, **fields}
    return _delta(
        reasoning_details=[detail if text is None else detail | {"text": text}]
    )


def _tool_call() -> dict:
    return {
        "choices": [
            {
                "index": 0,
                "delta": {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call-1",
                            "function": {"name": "echo", "arguments": "{}"},
                        }
                    ]
                },
                "finish_reason": "tool_calls",
            }
        ]
    }


async def _message(chunks: list[dict], request: CompletionRequest = REQUEST):
    """The assistant message a stream of these chunks ends in."""

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_sse(chunks))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = _result(await _collect(_openai(http), request))
    assert result.error is None
    return result.message


@pytest.mark.asyncio
async def test_a_long_thought_in_small_fragments_goes_back_as_one_signed_entry():
    """1,500 one-word fragments: kept apart they passed the reply's limit on
    their JSON alone, and filled the context window of the next tool round."""

    message = await _message(
        [
            *(_fragment(f" word{number % 10}") for number in range(1_500)),
            _fragment(signature="signed", format="anthropic-claude-v1", id="r-1"),
            _tool_call(),
        ]
    )

    thought = "".join(f" word{number % 10}" for number in range(1_500))
    details = [
        {
            "type": "reasoning.text",
            "format": "anthropic-claude-v1",
            "index": 0,
            "text": thought,
            "signature": "signed",
            "id": "r-1",
        }
    ]
    assert message.provider_reasoning_details == details

    counter = TokenCounter("openrouter")
    follow_up = CompletionRequest(
        messages=[
            *REQUEST.messages,
            message,
            ChatMessage(role="tool", content="ok", tool_call_id="call-1", name="echo"),
        ]
    )
    # The words once: not their JSON, and not a second time as plain text.
    assert counter.text(thought) <= counter.estimate(follow_up) < 5_000

    # The next tool round sends the entry back as it was put together.
    seen: dict = {}

    async def next_round(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(200, content=_sse([_delta(content="Done"), _stop()]))

    async with httpx.AsyncClient(transport=httpx.MockTransport(next_round)) as http:
        await _collect(_openai(http), follow_up)
    assert seen["messages"][1]["reasoning_details"] == details


@pytest.mark.asyncio
async def test_only_fragments_of_one_thought_are_joined():
    sealed = {"type": "reasoning.encrypted", "data": "c2VhbGVk", "id": "s", "index": 1}
    message = await _message(
        [
            _fragment("first "),
            _fragment("thought"),
            _fragment(text="", signature="one"),
            # The signature sealed the first thought: this is another one.
            _fragment("second"),
            _delta(reasoning_details=[sealed, sealed]),
            _delta(
                reasoning_details=[
                    {"type": "reasoning.summary", "summary": "In ", "index": 1},
                    {"type": "reasoning.summary", "summary": "short", "index": 1},
                    {"type": "reasoning.summary", "summary": "Next", "index": 2},
                ]
            ),
            _tool_call(),
        ]
    )

    assert message.provider_reasoning_details == [
        {
            "type": "reasoning.text",
            "format": "unknown",
            "index": 0,
            "text": "first thought",
            "signature": "one",
        },
        {"type": "reasoning.text", "format": "unknown", "index": 0, "text": "second"},
        # Sealed entries go back exactly as they came.
        sealed,
        sealed,
        {"type": "reasoning.summary", "summary": "In short", "index": 1},
        {"type": "reasoning.summary", "summary": "Next", "index": 2},
    ]


def _joined(*details: dict) -> list[tuple[str, str | None]]:
    """The text and signature of each entry these fragments become."""

    whole = ReasoningDetails()
    for detail in details:
        whole.add({"type": "reasoning.text", "index": 0, **detail})
    return [(item.get("text", ""), item.get("signature")) for item in whole.finish()]


@pytest.mark.parametrize(
    ("fragments", "entries"),
    [
        # A thought that arrives whole does not take in the next one's words.
        (
            [
                {"text": "one", "signature": "S1"},
                {"text": "two "},
                {"text": "2"},
                {"signature": "S2"},
            ],
            [("one", "S1"), ("two 2", "S2")],
        ),
        # Nor does one with its signature last, as Anthropic sends it.
        (
            [
                {"text": "one "},
                {"text": "1"},
                {"text": "", "signature": "S1"},
                {"text": "two"},
                {"text": "", "signature": "S2"},
            ],
            [("one 1", "S1"), ("two", "S2")],
        ),
        # A signature sent first, or with every piece, is of all the text.
        (
            [{"signature": "S1"}, {"text": "a"}, {"text": "b"}, {"text": "c"}],
            [("abc", "S1")],
        ),
        ([{"text": piece, "signature": "S1"} for piece in "abc"], [("abc", "S1")]),
    ],
)
def test_a_signature_stays_with_its_own_thought(fragments, entries):
    assert _joined(*fragments) == entries


@pytest.mark.asyncio
async def test_the_limit_on_thinking_counts_its_text():
    """16 characters a token, 16,384 at the least: past that it is cut off."""

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=_sse([*(_fragment("x" * 100) for _ in range(200)), _stop()])
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        small = await _collect(_openai(http), replace(REQUEST, max_tokens=100))
        roomy = await _collect(_openai(http), replace(REQUEST, max_tokens=4_096))

    assert "completion limit" in (_result(small).error or "")
    assert _result(roomy).error is None


def test_sealed_thinking_is_counted_for_what_the_model_reads():
    def tokens(details: list[dict]) -> int:
        call = ToolCall(id="c", name="echo", arguments="{}")
        message = ChatMessage(
            role="assistant", tool_calls=[call], provider_reasoning_details=details
        )
        return TokenCounter("openrouter").estimate(CompletionRequest([message]))

    sealed = [{"type": "reasoning.encrypted", "data": "QUJD" * 1_500}]
    assert tokens(sealed) - tokens([]) == 1_000


# -- a refusal --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_refusal_is_the_answer():
    message = await _message(
        [
            _delta(content=None, refusal="I can't help "),
            _delta(refusal="with that."),
            {"choices": [{"delta": {}, "finish_reason": "content_filter"}]},
        ]
    )
    assert message.content == "I can't help with that."


@pytest.mark.asyncio
async def test_a_refusal_without_words_is_named_as_one():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=_sse(
                [
                    _delta(reasoning="Hm."),
                    {"choices": [{"delta": {}, "finish_reason": "content_filter"}]},
                    {
                        "choices": [],
                        "usage": {
                            "prompt_tokens": 9_000,
                            "completion_tokens": 2_000,
                            "total_tokens": 11_000,
                        },
                    },
                ]
            ),
        )

    calls: list[ModelCallRecord] = []

    async def record(call: ModelCallRecord) -> None:
        calls.append(call)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = _openai(http)
        result = _result(await _collect(client, REQUEST))
        loop = AgentLoop(client, ToolRegistry(), "system")
        loop.configure_accounting(CallModel(token_kind="openrouter"), None, record)
        events = [event async for event in loop.run_turn("hi")]

    assert result.error_code == "provider_refused"
    assert "content filter" in (result.error or "")
    assert [item.code for item in events if item.type == "error"] == [
        "provider_refused"
    ]
    # Paid for like any answer, so it is booked with what the provider counted.
    [call] = calls
    assert (call.outcome, call.prompt_tokens, call.completion_tokens) == (
        "failed",
        9_000,
        2_000,
    )
