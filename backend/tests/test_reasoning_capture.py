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
from app.settings.models import ProviderKind
from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry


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
