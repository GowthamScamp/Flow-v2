from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.agent.events import ChatMessage, ToolCall
from app.llm.base import CompletionRequest
from app.llm.errors import ProviderConnectionError
from app.llm.ollama_client import OllamaClient


async def _collect(client, request):
    return [event async for event in client.stream(request)]


@pytest.mark.asyncio
async def test_ollama_discovery_and_model_capabilities():
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen3:8b",
                            "model": "qwen3:8b",
                            "size": 123,
                            "modified_at": "2026-01-01T00:00:00Z",
                            "details": {"family": "qwen3"},
                        }
                    ]
                },
            )
        assert request.url.path == "/api/show"
        assert json.loads(request.content) == {"model": "qwen3:8b"}
        return httpx.Response(
            200,
            json={
                "capabilities": ["completion", "tools", "vision"],
                "model_info": {"qwen3.context_length": 32768},
                "details": {"family": "qwen3"},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http)
        models = await client.list_models()
        shown = await client.show_model()

    assert [model.id for model in models] == ["qwen3:8b"]
    assert shown.context_window == 32768
    assert shown.capabilities.tool_calling is True
    assert shown.capabilities.vision is True


@pytest.mark.asyncio
async def test_ollama_pull_streams_progress():
    seen_payload = {}
    progress = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/pull"
        seen_payload.update(json.loads(request.content))
        body = "\n".join(
            [
                json.dumps({"status": "pulling manifest"}),
                json.dumps({"status": "downloading", "completed": 25, "total": 100}),
                json.dumps({"status": "success", "completed": 100, "total": 100}),
            ]
        )
        return httpx.Response(200, content=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="", client=http)
        await client.pull_model(
            "qwen3-coder:latest", lambda item: progress.append(item)
        )

    assert seen_payload == {"model": "qwen3-coder:latest", "stream": True}
    assert progress[-1]["completed"] == 100
    assert progress[-1]["status"] == "success"


@pytest.mark.asyncio
async def test_ollama_streams_text_and_maps_usage():
    seen_payload = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_payload.update(json.loads(request.content))
        body = "\n".join(
            [
                json.dumps(
                    {"message": {"role": "assistant", "content": "Hel"}, "done": False}
                ),
                json.dumps(
                    {"message": {"role": "assistant", "content": "lo"}, "done": False}
                ),
                json.dumps(
                    {
                        "message": {"role": "assistant", "content": ""},
                        "done": True,
                        "prompt_eval_count": 12,
                        "eval_count": 3,
                    }
                ),
            ]
        )
        return httpx.Response(
            200, content=body, headers={"content-type": "application/x-ndjson"}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", context_window=65_536, client=http)
        events = await _collect(
            client, CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
        )

    assert [event.delta for event in events if event.type == "text_delta"] == [
        "Hel",
        "lo",
    ]
    done = next(event for event in events if event.type == "done")
    assert done.result.message.content == "Hello"
    assert done.result.usage.total_tokens == 15
    assert seen_payload["model"] == "qwen3:8b"
    assert seen_payload["stream"] is True
    assert seen_payload["options"]["num_ctx"] == 65_536


@pytest.mark.asyncio
async def test_ollama_history_uses_function_index_and_tool_name():
    seen_payload = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_payload.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=json.dumps(
                {"message": {"role": "assistant", "content": "done"}, "done": True}
            ),
        )

    history = [
        ChatMessage(
            role="assistant",
            tool_calls=[
                ToolCall(
                    id="internal-id", name="read_file", arguments='{"path":"a.py"}'
                )
            ],
            provider_reasoning="checking the path",
        ),
        ChatMessage(
            role="tool",
            content="contents",
            tool_call_id="internal-id",
            name="read_file",
        ),
    ]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await _collect(
            OllamaClient(model="qwen3:8b", client=http),
            CompletionRequest(messages=history),
        )

    assistant = seen_payload["messages"][0]
    tool_result = seen_payload["messages"][1]
    assert assistant["tool_calls"][0]["function"]["index"] == 0
    assert assistant["thinking"] == "checking the path"
    assert "id" not in assistant["tool_calls"][0]
    assert tool_result["tool_name"] == "read_file"
    assert "tool_call_id" not in tool_result


@pytest.mark.asyncio
async def test_ollama_accumulates_streamed_tool_call_arguments():
    async def handler(request: httpx.Request) -> httpx.Response:
        body = "\n".join(
            [
                json.dumps(
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "tool-1",
                                    "function": {
                                        "index": 0,
                                        "name": "run_",
                                        "arguments": '{"command":"py',
                                    },
                                }
                            ],
                        },
                        "done": False,
                    }
                ),
                json.dumps(
                    {
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "function": {
                                        "index": 0,
                                        "name": "tests",
                                        "arguments": 'test"}',
                                    },
                                }
                            ],
                        },
                        "done": False,
                    }
                ),
                json.dumps(
                    {"message": {"role": "assistant", "content": ""}, "done": True}
                ),
            ]
        )
        return httpx.Response(200, content=body)

    request = CompletionRequest(
        messages=[ChatMessage(role="user", content="test")],
        tools=[
            {
                "name": "run_tests",
                "description": "Run tests",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(
            OllamaClient(model="qwen3:8b", supports_tools=True, client=http), request
        )

    done = next(event for event in events if event.type == "done")
    call = done.result.message.tool_calls[0]
    assert done.result.stop_reason == "tool_calls"
    assert call.id == "tool-1"
    assert call.name == "run_tests"
    assert json.loads(call.arguments) == {"command": "pytest"}


@pytest.mark.asyncio
async def test_ollama_blocks_tools_when_model_capability_is_false():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(500))
    ) as http:
        client = OllamaClient(model="text-only", supports_tools=False, client=http)
        events = await _collect(
            client,
            CompletionRequest(
                messages=[ChatMessage(role="user", content="go")],
                tools=[{"name": "read_file", "parameters": {"type": "object"}}],
            ),
        )
    done = events[-1]
    assert done.result.stop_reason == "error"
    assert "does not support" in done.result.error


@pytest.mark.asyncio
async def test_ollama_unavailable_has_actionable_error():
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        with pytest.raises(ProviderConnectionError) as raised:
            await client.list_models()
    assert raised.value.code == "ollama_unavailable"
    assert "Install Ollama" in str(raised.value)


@pytest.mark.asyncio
async def test_ollama_retries_transient_http_failure_before_output():
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(503, json={"error": "loading model"})
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "message": {"role": "assistant", "content": "ready"},
                    "done": True,
                    "eval_count": 1,
                }
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(
            model="qwen3:8b", client=http, max_retries=1, base_backoff=0.0
        )
        events = await _collect(
            client, CompletionRequest(messages=[ChatMessage(role="user", content="hi")])
        )
    assert calls == 2
    assert [event.type for event in events] == ["retry", "text_delta", "done"]


@pytest.mark.asyncio
async def test_ollama_does_not_retry_after_thinking_is_visible():
    calls = 0

    class FailingBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield (
                b'{"message":{"role":"assistant","thinking":"started"},"done":false}\n'
            )
            raise httpx.ReadError("stream failed")

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, stream=FailingBody())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await _collect(
            OllamaClient(
                model="qwen3:8b",
                client=http,
                max_retries=2,
                base_backoff=0.0,
            ),
            CompletionRequest(messages=[ChatMessage(role="user", content="hi")]),
        )

    assert calls == 1
    assert [event.type for event in events] == ["reasoning_delta", "done"]
    assert events[-1].result.stop_reason == "error"


@pytest.mark.asyncio
async def test_cancelling_ollama_stream_closes_http_response():
    started = asyncio.Event()
    closed = asyncio.Event()

    class SlowBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield (
                json.dumps(
                    {
                        "message": {"role": "assistant", "content": "partial"},
                        "done": False,
                    }
                ).encode()
                + b"\n"
            )
            started.set()
            await asyncio.Event().wait()

        async def aclose(self):
            closed.set()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=SlowBody())

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http)
        task = asyncio.create_task(
            _collect(
                client,
                CompletionRequest(messages=[ChatMessage(role="user", content="hi")]),
            )
        )
        await asyncio.wait_for(started.wait(), timeout=1.0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.wait_for(closed.wait(), timeout=1.0)


@pytest.mark.asyncio
async def test_absent_capability_list_stays_unknown_not_unsupported():
    """Older daemons omit `capabilities`; that must not read as "no tools".

    ProviderCapabilities is tri-state on purpose and OllamaClient.stream() only
    refuses tools when tool_calling is exactly False, so collapsing "unknown" to
    False permanently disabled tool calling for any profile tested against a
    daemon that does not report capabilities.
    """

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/show"
        return httpx.Response(200, json={"details": {"family": "llama"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        info = await client.show_model("qwen3:8b")

    assert info.capabilities.tool_calling is None
    assert info.capabilities.vision is None
    assert info.capabilities.reasoning is None


@pytest.mark.asyncio
async def test_a_reported_capability_list_still_yields_false_for_absent_entries():
    """The tri-state fix must not stop real "unsupported" answers landing."""

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"capabilities": ["completion"]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        info = await client.show_model("qwen3:8b")

    assert info.capabilities.tool_calling is False
    assert info.capabilities.reasoning is False


@pytest.mark.asyncio
async def test_show_model_reports_the_thinking_capability():
    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"capabilities": ["completion", "tools", "thinking"]}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        info = await client.show_model("qwen3:8b")

    assert info.capabilities.reasoning is True
    assert info.capabilities.tool_calling is True


@pytest.mark.asyncio
async def test_probe_chat_streams_a_bounded_completion_without_tools():
    """The probe must run the model, and must not send a tools array.

    Ollama rejects `tools` outright on text-only models, so probing with one
    would fail a perfectly healthy profile.
    """

    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=json.dumps(
                {
                    "message": {"role": "assistant", "content": "OK"},
                    "done": True,
                    "eval_count": 1,
                }
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        await client.probe_chat()

    assert seen["model"] == "qwen3:8b"
    assert "tools" not in seen
    assert seen["options"]["num_predict"] == 8


@pytest.mark.asyncio
async def test_probe_chat_raises_when_the_daemon_cannot_generate():
    async def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="qwen3:8b", client=http, max_retries=0)
        with pytest.raises(ProviderConnectionError):
            await client.probe_chat()
