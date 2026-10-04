"""Provider-neutral inputs survive translation, persistence and failure handling."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from pydantic import ValidationError

from app.agent.content import DocumentPart, ImagePart, TextPart, content_text
from app.agent.events import ChatMessage, Usage
from app.agent.serialize import usage_to_dict
from app.llm.base import (
    CacheHints,
    CompletionRequest,
    NamedToolChoice,
    ReasoningOptions,
    StreamTextDelta,
)
from app.llm.errors import ProviderError
from app.llm.http_utils import to_openai_messages
from app.llm.ollama_client import OllamaClient
from app.llm.openai_compatible_client import OpenAICompatibleClient
from app.llm.openrouter_client import OpenRouterClient
from app.llm.recordings import RecordingLLMClient, ReplayLLMClient
from app.memory.db import SessionStore


def test_openai_parts_keep_order_and_use_data_urls():
    message = ChatMessage(
        role="user",
        content=[
            TextPart(text="Compare these"),
            ImagePart(media_type="image/png", data="aGVsbG8="),
            DocumentPart(
                media_type="application/pdf", data="aGVsbG8=", filename="paper.pdf"
            ),
        ],
    )
    assert to_openai_messages([message])[0]["content"] == [
        {"type": "text", "text": "Compare these"},
        {
            "type": "image_url",
            "image_url": {"url": "data:image/png;base64,aGVsbG8=", "detail": "auto"},
        },
        {
            "type": "file",
            "file": {
                "filename": "paper.pdf",
                "file_data": "data:application/pdf;base64,aGVsbG8=",
            },
        },
    ]
    assert content_text(message.content) == "Compare these"


def test_ollama_parts_use_images_without_converting_binary_to_text():
    message = ChatMessage(
        role="user",
        content=[
            TextPart(text="Describe"),
            ImagePart(media_type="image/png", data="aGVsbG8="),
        ],
    )
    assert to_openai_messages([message], ollama=True) == [
        {"role": "user", "content": "Describe", "images": ["aGVsbG8="]}
    ]
    with pytest.raises(ProviderError, match="PDF"):
        to_openai_messages(
            [ChatMessage(role="user", content=[DocumentPart(data="aGVsbG8=")])],
            ollama=True,
        )


def test_unresolved_paths_never_open_or_leave_the_adapter(tmp_path):
    path = tmp_path / "private.png"
    path.write_bytes(b"secret")
    message = ChatMessage(
        role="user", content=[ImagePart(media_type="image/png", path=str(path))]
    )
    with pytest.raises(ProviderError, match="resolved") as error:
        to_openai_messages([message])
    assert error.value.kind == "invalid_request"
    assert str(path) not in str(error.value)


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"data": "aGVsbG8=", "path": "private.png"},
        {"data": "bad base64!"},
        {"data": "aGVsbG8=", "media_type": "image/svg+xml"},
    ],
)
def test_image_source_is_unambiguous_and_validated(fields):
    with pytest.raises(ValidationError):
        ImagePart(**fields)


def test_request_controls_and_unknown_cache_usage():
    request = CompletionRequest(
        messages=[],
        reasoning=ReasoningOptions(effort="high"),
        tool_choice="none",
        stop=["END"],
        cache_hints=CacheHints(system=True),
    )
    assert request.reasoning.effort == "high"
    assert request.cache_hints.system is True
    assert "cache_read_tokens" not in usage_to_dict(Usage())
    assert "cache_write_tokens" not in usage_to_dict(Usage())
    assert (
        usage_to_dict(Usage(cache_read_tokens=0, cache_write_tokens=15))[
            "cache_read_tokens"
        ]
        == 0
    )


@pytest.mark.parametrize(
    "fields",
    [
        {"thinking_budget": 0},
        {"effort": "unknown"},
        {"effort": "high", "thinking_budget": 1000},
    ],
)
def test_invalid_reasoning_controls_are_rejected(fields):
    with pytest.raises(ValidationError):
        ReasoningOptions(**fields)


@pytest.mark.parametrize(
    "kind",
    [
        "rate_limited",
        "overloaded",
        "auth",
        "invalid_request",
        "context_length",
        "network",
        "timeout",
        "cancelled",
        "server",
    ],
)
def test_typed_errors_preserve_legacy_code_and_redact_provider_message(kind):
    error = ProviderError(
        "Request failed",
        kind=kind,
        code="provider_error",
        retry_after=120,
        provider_message="Authorization: Bearer test-secret-value",
    )
    assert error.kind == kind
    assert error.code == "provider_error"
    assert error.retry_after == error.retry_after_s == 60
    assert "test-secret-value" not in error.provider_message


@pytest.mark.parametrize("delay", [float("nan"), float("inf"), -1])
def test_invalid_retry_delays_cannot_reach_a_sleep(delay):
    with pytest.raises(ValueError):
        ProviderError("failed", retry_after=delay)


@pytest.mark.asyncio
async def test_parts_upgrade_preserves_old_text_and_ids(tmp_path):
    path = tmp_path / "code_chat.db"
    store = SessionStore(path)
    session_id = await store.create_session("chat")
    legacy_text = '[{"type":"text","text":"still literal text"}]'
    await store.append(session_id, ChatMessage(role="user", content=legacy_text))
    with closing(sqlite3.connect(path)) as connection, connection:
        old_id = connection.execute("SELECT id FROM messages").fetchone()[0]
        connection.execute("ALTER TABLE messages DROP COLUMN content_parts")
        connection.execute("DELETE FROM session_migrations WHERE version=9")
        connection.execute("UPDATE schema_meta SET value='8'")
    store = SessionStore(path)
    parts = [
        TextPart(text="question"),
        ImagePart(media_type="image/png", data="aGVsbG8="),
    ]
    await store.append(session_id, ChatMessage(role="user", content=parts))
    restored = await SessionStore(path).messages(session_id)
    assert restored[0].content == legacy_text
    assert restored[1].content == parts
    with closing(sqlite3.connect(path)) as connection:
        assert (
            connection.execute("SELECT id FROM messages ORDER BY seq").fetchone()[0]
            == old_id
        )
    assert len(list((tmp_path / "backups").glob("code_chat-v8-*.db"))) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "ollama"])
@pytest.mark.parametrize("counts", ["missing", "partial", "complete"])
async def test_missing_usage_is_unknown_and_cache_zero_is_reported(provider, counts):
    async def handler(request):
        if provider == "ollama":
            chunk = {"message": {"content": "OK"}, "done": True}
            if counts != "missing":
                chunk["prompt_eval_count"] = 3
            if counts == "complete":
                chunk.update(eval_count=1, prompt_eval_cached_count=0)
            return httpx.Response(200, content=json.dumps(chunk) + "\n")
        chunk = {"choices": [{"delta": {"content": "OK"}, "finish_reason": "stop"}]}
        if counts != "missing":
            chunk["usage"] = {"prompt_tokens": 3}
        if counts == "complete":
            chunk["usage"].update(
                completion_tokens=1, prompt_tokens_details={"cached_tokens": 0}
            )
        return httpx.Response(
            200, content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = (
            OllamaClient(model="test", client=http)
            if provider == "ollama"
            else OpenAICompatibleClient(
                api_key="fixture-key", model="test", client=http
            )
        )
        events = [
            event
            async for event in client.stream(
                CompletionRequest(messages=[ChatMessage(role="user", content="test")])
            )
        ]
    result = events[-1].result
    assert result.stop_reason == "end_turn"
    if counts == "complete":
        assert result.usage.total_tokens == 4
        assert result.usage.cache_read_tokens == 0
        assert result.usage.cache_write_tokens is None
    else:
        assert result.usage is None


@pytest.mark.asyncio
@pytest.mark.parametrize("provider", ["openai", "openrouter"])
async def test_http_request_controls_are_translated(provider):
    seen = {}

    async def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=(
                'data: {"choices":[{"delta":{"content":"OK"},'
                '"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client_type = (
            OpenRouterClient if provider == "openrouter" else OpenAICompatibleClient
        )
        client = client_type(api_key="fixture-key", model="test", client=http)
        request = CompletionRequest(
            messages=[ChatMessage(role="user", content="test")],
            tools=[{"name": "read_file"}],
            tool_choice=NamedToolChoice(name="read_file"),
            stop=["END"],
            reasoning=ReasoningOptions(effort="high"),
        )
        events = [event async for event in client.stream(request)]
    assert events[-1].result.stop_reason == "end_turn"
    assert seen["stop"] == ["END"]
    assert seen["tool_choice"] == {
        "type": "function",
        "function": {"name": "read_file"},
    }
    assert (
        seen.get("reasoning") == {"effort": "high"}
        if provider == "openrouter"
        else seen["reasoning_effort"] == "high"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [-1, True, 1.5, "nan"])
async def test_malformed_token_counts_stay_unknown(count):
    async def handler(request):
        chunk = {
            "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": count, "completion_tokens": 1},
        }
        return httpx.Response(
            200, content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenAICompatibleClient(
            api_key="fixture-key", model="test", client=http
        )
        events = [
            event async for event in client.stream(CompletionRequest(messages=[]))
        ]
    assert events[-1].result.usage is None


def test_binary_validation_errors_do_not_print_private_data():
    with pytest.raises(ValidationError) as error:
        ImagePart(data="private-binary-fixture-invalid-base64")
    assert "private-binary-fixture" not in str(error.value)


@pytest.mark.asyncio
async def test_disabling_tools_does_not_require_a_tool_capable_ollama_model():
    seen = {}

    async def handler(request):
        assert request.url.path == "/api/chat"
        seen.update(json.loads(request.content))
        return httpx.Response(200, content='{"message":{"content":"OK"},"done":true}\n')

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OllamaClient(model="test", client=http, supports_tools=False)
        events = [
            event
            async for event in client.stream(
                CompletionRequest(
                    messages=[], tools=[{"name": "read_file"}], tool_choice="none"
                )
            )
        ]
    assert events[-1].result.stop_reason == "end_turn"
    assert "tools" not in seen


@pytest.mark.asyncio
async def test_error_recording_preserves_v2_attributes(tmp_path):
    class FailedClient:
        async def stream(self, request):
            yield StreamTextDelta("")
            raise ProviderError(
                "Unavailable", kind="overloaded", retry_after=2, provider_message="Busy"
            )

    path = tmp_path / "failure.json"
    request = CompletionRequest(messages=[ChatMessage(role="user", content="test")])
    recorder = RecordingLLMClient(
        FailedClient(), path, provider="fixture", origin="scripted"
    )
    with pytest.raises(ProviderError):
        _ = [event async for event in recorder.stream(request)]
    with pytest.raises(ProviderError) as failure:
        _ = [event async for event in ReplayLLMClient(path).stream(request)]
    assert failure.value.kind == "overloaded"
    assert failure.value.retry_after == 2
    assert failure.value.provider_message == "Busy"


@pytest.mark.asyncio
@pytest.mark.parametrize("stamp", ["8", "broken"])
async def test_version_stamp_repair_keeps_existing_parts(tmp_path, stamp):
    path = tmp_path / "repair.db"
    store = SessionStore(path)
    session_id = await store.create_session("chat")
    parts = [TextPart(text="Keep these parts"), ImagePart(data="aGVsbG8=")]
    await store.append(session_id, ChatMessage(role="user", content=parts))
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("UPDATE schema_meta SET value=?", (stamp,))
    restored = await SessionStore(path).messages(session_id)
    assert restored[0].content == parts


@pytest.mark.asyncio
async def test_openrouter_cache_writes_are_read_from_usage_details():
    async def handler(request):
        chunk = {
            "choices": [{"delta": {}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": 4,
                "completion_tokens": 1,
                "prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 4},
            },
        }
        return httpx.Response(
            200, content=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n"
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = OpenRouterClient(api_key="fixture-key", model="test", client=http)
        events = [
            event async for event in client.stream(CompletionRequest(messages=[]))
        ]
    assert events[-1].result.usage.cache_write_tokens == 4
