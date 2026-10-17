"""Documentation-derived offline fixtures; no Anthropic key or live calls."""

from __future__ import annotations

import asyncio
import importlib
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from app.agent.content import DocumentPart, ImagePart, TextPart
from app.agent.events import ChatMessage
from app.agent.loop import AgentLoop
from app.llm.base import (
    CacheHints,
    CompletionRequest,
    NamedToolChoice,
    ReasoningOptions,
)
from app.llm.errors import ProviderConfigurationError
from app.llm.factory import build_provider_client
from app.llm.http_utils import ProviderProtocolError
from app.settings import MemorySecretStore, ProviderCapabilities, ProviderProfile
from app.tools.base import ToolContext
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry


def adapter(http, **kwargs):
    module = importlib.import_module("app.llm.anthropic_client")
    return module.AnthropicClient(
        api_key="fixture-anthropic-key",
        model="claude-haiku-4-5",
        client=http,
        max_retries=kwargs.pop("max_retries", 0),
        **kwargs,
    )


def frame(kind, **fields):
    return {"type": kind, **fields}


def sse(events):
    return "".join(
        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events
    ).encode()


def start(usage=None):
    return frame(
        "message_start",
        message={
            "role": "assistant",
            "content": [],
            "usage": usage
            if usage is not None
            else {"input_tokens": 11, "output_tokens": 1},
        },
    )


def block(index, value, *deltas):
    return [
        frame("content_block_start", index=index, content_block=value),
        *[frame("content_block_delta", index=index, delta=delta) for delta in deltas],
        frame("content_block_stop", index=index),
    ]


def final(reason="end_turn", usage=None):
    return [
        frame(
            "message_delta",
            delta={"stop_reason": reason},
            usage=usage if usage is not None else {"output_tokens": 5},
        ),
        frame("message_stop"),
    ]


def text_events():
    return [
        start(),
        frame("ping"),
        frame("future_event", value="ignored"),
        *block(
            0, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Hello"}
        ),
        *final(),
    ]


def request(**kwargs):
    return CompletionRequest(
        messages=[ChatMessage(role="user", content="Hi")], **kwargs
    )


async def collect(http, req=None, **kwargs):
    return [event async for event in adapter(http, **kwargs).stream(req or request())]


def result(events):
    return next(event.result for event in events if event.type == "done")


@pytest.mark.asyncio
async def test_text_headers_usage_and_single_terminal():
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(200, content=sse(text_events()))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await collect(http)
    assert [e.delta for e in events if e.type == "text_delta"] == ["Hello"]
    assert len([e for e in events if e.type == "done"]) == 1
    assert result(events).message.content == "Hello"
    assert result(events).usage.prompt_tokens == 11
    assert result(events).usage.completion_tokens == 5
    assert result(events).usage.total_tokens == 16
    assert seen[0].url.path == "/v1/messages"
    assert seen[0].headers["x-api-key"] == "fixture-anthropic-key"
    assert seen[0].headers["anthropic-version"] == "2023-06-01"
    assert seen[0].headers["accept-encoding"] == "identity"
    assert "authorization" not in seen[0].headers
    assert json.loads(seen[0].content)["stream"] is True


@pytest.mark.asyncio
async def test_signed_thinking_and_redacted_blocks_survive_real_agent_tool_loop(
    tmp_path,
):
    bodies = []
    thinking = {
        "type": "thinking",
        "thinking": "checking",
        "signature": "opaque-signature",
    }
    redacted = {"type": "redacted_thinking", "data": "opaque-encrypted-data"}

    def handler(req):
        # The loop sizes each request with count_tokens (2.8) before sending it.
        if req.url.path.endswith("count_tokens"):
            return httpx.Response(200, json={"input_tokens": 50})
        bodies.append(json.loads(req.content))
        if len(bodies) == 2:
            return httpx.Response(200, content=sse(text_events()))
        return httpx.Response(
            200,
            content=sse(
                [
                    start(),
                    *block(
                        0,
                        {"type": "thinking", "thinking": "", "signature": ""},
                        {"type": "thinking_delta", "thinking": "checking"},
                        {"type": "signature_delta", "signature": "opaque-"},
                        {"type": "signature_delta", "signature": "signature"},
                    ),
                    *block(1, redacted),
                    *block(
                        2,
                        {"type": "text", "text": ""},
                        {"type": "text_delta", "text": "Working."},
                    ),
                    *block(
                        3,
                        {
                            "type": "tool_use",
                            "id": "call_echo",
                            "name": "echo",
                            "input": {},
                        },
                        {"type": "input_json_delta", "partial_json": '{"text":'},
                        {"type": "input_json_delta", "partial_json": '"hello"}'},
                    ),
                    *final("tool_use"),
                ]
            ),
        )

    tools = ToolRegistry(ToolContext(workspace_dir=tmp_path))
    tools.register(EchoTool())
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        loop = AgentLoop(adapter(http), tools, "Use echo when asked.")
        events = [event async for event in loop.run_turn("Echo hello")]
    assert len(bodies) == 2
    assistant = next(m for m in bodies[1]["messages"] if m["role"] == "assistant")
    assert assistant["content"][:2] == [thinking, redacted]
    assert assistant["content"][2] == {"type": "text", "text": "Working."}
    assert assistant["content"][3]["input"] == {"text": "hello"}
    assert bodies[1]["messages"][-1]["content"][0]["type"] == "tool_result"
    assert bodies[1]["messages"][-1]["content"][0]["tool_use_id"] == "call_echo"
    assert "checking" not in "".join(e.delta for e in events if e.type == "text_delta")
    assert all(not m.provider_reasoning_details for m in loop.history)


@pytest.mark.asyncio
async def test_multimodal_system_tools_cache_and_count_tokens_use_same_translation():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        if req.url.path.endswith("count_tokens"):
            return httpx.Response(200, json={"input_tokens": 123})
        return httpx.Response(200, content=sse(text_events()))

    req = CompletionRequest(
        messages=[
            ChatMessage(role="system", content="System"),
            ChatMessage(
                role="user",
                content=[
                    TextPart(text="Look"),
                    ImagePart(media_type="image/png", data="aGk="),
                    DocumentPart(data="aGk=", filename="report.pdf"),
                ],
            ),
        ],
        tools=[
            {"name": "echo", "description": "Echo", "parameters": {"type": "object"}}
        ],
        tool_choice=NamedToolChoice(name="echo"),
        stop=["END"],
        cache_hints=CacheHints(system=True, tools=True, last_user=True),
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = adapter(http)
        assert result([e async for e in client.stream(req)]).stop_reason == "end_turn"
        assert await client.count_tokens(req) == 123
    payload = bodies[0]
    assert payload["system"] == [
        {"type": "text", "text": "System", "cache_control": {"type": "ephemeral"}}
    ]
    assert payload["tools"][0]["input_schema"] == {"type": "object"}
    assert payload["tools"][0]["cache_control"] == {"type": "ephemeral"}
    assert payload["tool_choice"] == {"type": "tool", "name": "echo"}
    assert payload["stop_sequences"] == ["END"]
    parts = payload["messages"][0]["content"]
    assert parts[1]["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": "aGk=",
    }
    assert parts[2]["source"]["media_type"] == "application/pdf"
    assert parts[2]["cache_control"] == {"type": "ephemeral"}
    for key in ("messages", "system", "tools", "tool_choice", "model"):
        assert bodies[1][key] == payload[key]
    assert "stream" not in bodies[1] and "max_tokens" not in bodies[1]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "usage, expected",
    [
        (
            {
                "input_tokens": 10,
                "output_tokens": 2,
                "cache_read_input_tokens": 20,
                "cache_creation_input_tokens": 30,
            },
            (60, 20, 30),
        ),
        (
            {
                "input_tokens": 10,
                "output_tokens": 2,
                "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
            },
            (10, 0, 0),
        ),
        ({"input_tokens": 10, "output_tokens": 2}, (10, None, None)),
        ({"input_tokens": "10", "output_tokens": 2}, None),
        ({"output_tokens": 2}, None),
    ],
)
async def test_cache_usage_counts_all_input_classes_once(usage, expected):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200,
                content=sse(
                    [
                        start(usage),
                        *text_events()[3:-2],
                        *final(usage={"output_tokens": 7}),
                    ]
                ),
            )
        )
    ) as http:
        done = result(await collect(http))
    if expected is None:
        assert done.usage is None
    else:
        assert (
            done.usage.prompt_tokens,
            done.usage.cache_read_tokens,
            done.usage.cache_write_tokens,
        ) == expected
        assert done.usage.completion_tokens == 7


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status, code, calls",
    [
        (429, "provider_rate_limited", 2),
        (529, "provider_http_error", 2),
        (401, "provider_authentication_failed", 1),
        (400, "provider_http_error", 1),
    ],
)
async def test_http_errors_retry_only_transient_and_redact(status, code, calls):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(
            status,
            json={
                "type": "error",
                "error": {
                    "type": "overloaded_error",
                    "message": "bad fixture-anthropic-key",
                },
            },
            headers={"retry-after-ms": "0"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await collect(http, max_retries=1, base_backoff=0)
    assert len(seen) == calls
    assert result(events).stop_reason == "error"
    assert result(events).error_code == code
    assert "fixture-anthropic-key" not in result(events).error


@pytest.mark.asyncio
@pytest.mark.parametrize("prefix, expected", [([], 2), (text_events()[:-2], 1)])
async def test_sse_overload_retry_and_never_retry_visible_output(prefix, expected):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(
            200,
            content=sse(
                [
                    *prefix,
                    frame(
                        "error",
                        error={"type": "overloaded_error", "message": "busy"},
                    ),
                ]
            ),
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        events = await collect(http, max_retries=1, base_backoff=0)
    assert len(seen) == expected
    assert result(events).stop_reason == "error"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reasoning, expected",
    [
        (
            ReasoningOptions(thinking_budget=1024),
            {"thinking": {"type": "enabled", "budget_tokens": 1024}},
        ),
        (
            ReasoningOptions(effort="high"),
            {
                "thinking": {"type": "adaptive", "display": "summarized"},
                "output_config": {"effort": "high"},
            },
        ),
        (ReasoningOptions(effort="none"), {"thinking": {"type": "disabled"}}),
    ],
)
async def test_reasoning_controls_omit_incompatible_sampling(reasoning, expected):
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, content=sse(text_events()))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert (
            result(
                await collect(http, request(reasoning=reasoning, max_tokens=4096))
            ).stop_reason
            == "end_turn"
        )
    assert expected.items() <= bodies[0].items()
    if reasoning.effort != "none":
        assert "temperature" not in bodies[0]


# B-072. What the Models API reports decides what a request may carry. Current
# Claude models take adaptive thinking but no manual budgets, and they reject
# sampling parameters: the default temperature failed every request on them,
# the connection test included.
CURRENT = ProviderCapabilities(
    reasoning=True,
    thinking_budget=False,
    reasoning_efforts=["low", "medium", "high", "xhigh", "max"],
)
LEGACY = ProviderCapabilities(reasoning=True, thinking_budget=True)


async def _sent(req, *, capabilities=None, events=None):
    bodies = []

    def handler(sent):
        bodies.append(json.loads(sent.content))
        return httpx.Response(200, content=sse(events or text_events()))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = adapter(http, capabilities=capabilities)
        received = [event async for event in client.stream(req)]
    return bodies, received


@pytest.mark.asyncio
async def test_a_current_model_gets_no_sampling_and_visible_thinking():
    bodies, _ = await _sent(request(max_tokens=4096), capabilities=CURRENT)

    assert "temperature" not in bodies[0]
    # Thinking is always on there and its text is omitted unless asked for:
    # the thinking card stayed empty through a long pause.
    assert bodies[0]["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert "output_config" not in bodies[0]


@pytest.mark.asyncio
async def test_an_effort_on_a_current_model_is_adaptive_and_summarized():
    bodies, _ = await _sent(
        request(reasoning=ReasoningOptions(effort="high"), max_tokens=4096),
        capabilities=CURRENT,
    )

    assert bodies[0]["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert bodies[0]["output_config"] == {"effort": "high"}
    assert "temperature" not in bodies[0]


@pytest.mark.asyncio
async def test_a_model_with_manual_budgets_keeps_sampling_and_no_default_thinking():
    bodies, _ = await _sent(request(max_tokens=4096), capabilities=LEGACY)

    assert bodies[0]["temperature"] == 0.2
    assert "thinking" not in bodies[0]


@pytest.mark.asyncio
async def test_unknown_capabilities_send_neither_sampling_nor_thinking():
    bodies, _ = await _sent(request(max_tokens=4096))

    assert "temperature" not in bodies[0]
    assert "thinking" not in bodies[0]


@pytest.mark.asyncio
async def test_helper_calls_stay_without_requested_thinking():
    # Titles, compaction and the probe ask for no reasoning explicitly.
    bodies, _ = await _sent(
        request(reasoning=ReasoningOptions(), max_tokens=24), capabilities=CURRENT
    )

    assert "thinking" not in bodies[0]
    assert "temperature" not in bodies[0]


@pytest.mark.asyncio
async def test_the_connection_test_sends_no_temperature_to_a_current_model():
    bodies = []

    def handler(sent):
        bodies.append(json.loads(sent.content))
        return httpx.Response(200, content=sse(text_events()))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        await adapter(http, capabilities=CURRENT).probe_chat()

    assert "temperature" not in bodies[0]


@pytest.mark.asyncio
async def test_a_refusal_is_reported_rather_than_returned_as_an_empty_answer():
    events = [
        start(),
        *block(0, {"type": "text", "text": ""}, {"type": "text_delta", "text": "I"}),
        frame(
            "message_delta",
            delta={
                "stop_reason": "refusal",
                "stop_details": {"type": "refusal", "category": "cyber"},
            },
            usage={"output_tokens": 2},
        ),
        frame("message_stop"),
    ]

    _, received = await _sent(
        request(max_tokens=4096), capabilities=CURRENT, events=events
    )

    done = result(received)
    assert done.stop_reason == "error"
    assert done.error_code == "provider_refused"
    assert "cyber" in (done.error or "")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "reasoning",
    [
        ReasoningOptions(thinking_budget=1),
        ReasoningOptions(thinking_budget=4096),
        ReasoningOptions(effort="minimal"),
    ],
)
async def test_invalid_reasoning_controls_fail_before_network(reasoning):
    def handler(_):
        pytest.fail("Invalid controls must not be sent")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert (
            result(
                await collect(http, request(reasoning=reasoning, max_tokens=4096))
            ).stop_reason
            == "error"
        )


@pytest.mark.asyncio
async def test_models_paginate_capabilities_and_count_tokens_validation():
    seen = []

    def handler(req):
        seen.append(req)
        if req.url.path.endswith("count_tokens"):
            return httpx.Response(200, json={"input_tokens": "oops"})
        if "after_id" in req.url.params:
            return httpx.Response(
                200,
                json={
                    "data": [{"id": "second", "display_name": "Second"}],
                    "has_more": False,
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "first",
                        "display_name": "First",
                        "max_input_tokens": 200000,
                        "max_tokens": 64000,
                        "capabilities": {
                            "image_input": {"supported": True},
                            "thinking": {"supported": True},
                            "structured_outputs": {"supported": False},
                        },
                    }
                ],
                "has_more": True,
                "last_id": "first",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = adapter(http)
        models = await client.list_models()
        with pytest.raises(Exception, match="token"):
            await client.count_tokens(request())
    assert [m.id for m in models] == ["first", "second"]
    assert models[0].context_window == 200000
    assert models[0].capabilities.vision is True
    assert models[0].capabilities.reasoning is True
    assert models[0].details["max_tokens"] == 64000
    assert seen[1].url.params["after_id"] == "first"


@pytest.mark.asyncio
async def test_repeated_pagination_cursor_is_bounded():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"data": [], "has_more": True, "last_id": "same"}
            )
        )
    ) as http:
        with pytest.raises(Exception, match="pagination"):
            await adapter(http).list_models()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "events",
    [
        text_events()[:-1],
        [start(), frame("message_stop")],
        [
            start(),
            frame(
                "content_block_delta",
                index=0,
                delta={"type": "text_delta", "text": "bad"},
            ),
        ],
        [
            start(),
            *block(
                0,
                {"type": "tool_use", "id": "call", "name": "echo", "input": {}},
                {"type": "input_json_delta", "partial_json": "broken"},
            ),
            *final("tool_use"),
        ],
        [
            start(),
            *block(0, {"type": "thinking", "thinking": "private", "signature": ""}),
            *final(),
        ],
    ],
)
async def test_truncated_or_malformed_streams_never_report_success(events):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=sse(events))
        )
    ) as http:
        assert result(await collect(http)).stop_reason == "error"


class WaitingBody(httpx.AsyncByteStream):
    def __init__(self):
        self.entered = asyncio.Event()
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        yield sse(text_events()[:-2])
        self.entered.set()
        await asyncio.Event().wait()

    async def aclose(self):
        self.closed = True


@pytest.mark.asyncio
async def test_request_cancellation_closes_http_response():
    body = WaitingBody()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    ) as http:
        task = asyncio.create_task(collect(http))
        await asyncio.wait_for(body.entered.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert body.closed


@pytest.mark.asyncio
async def test_unresolved_attachment_never_reads_path_or_calls_provider():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail("Must not call"))
    ) as http:
        done = result(
            await collect(
                http,
                CompletionRequest(
                    messages=[
                        ChatMessage(
                            role="user",
                            content=[
                                ImagePart(
                                    media_type="image/png", path="private-file.png"
                                )
                            ],
                        )
                    ]
                ),
            )
        )
    assert done.stop_reason == "error"
    assert "private-file.png" not in done.error


@pytest.mark.asyncio
async def test_registry_builds_with_credential_reference_and_requires_key():
    profile = ProviderProfile(
        name="Anthropic", kind="anthropic", model="claude-haiku-4-5"
    )
    with pytest.raises(ProviderConfigurationError, match="key"):
        build_provider_client(profile)
    secrets = MemorySecretStore()
    profile.secret_ref = secrets.put(
        "fixture-anthropic-key", reference="memory:anthropic-fixture"
    )
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=sse(text_events()))
        )
    ) as http:
        client = build_provider_client(profile, secrets=secrets, http_client=http)
        assert (
            result([e async for e in client.stream(request())]).stop_reason
            == "end_turn"
        )


@pytest.mark.asyncio
async def test_explicit_partial_stream_close_releases_http():
    body = WaitingBody()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=body))
    ) as http:
        stream = adapter(http).stream(request())
        assert (await anext(stream)).type == "text_delta"
        await stream.aclose()
        assert body.closed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "raw", [b"data: broken\n\n", b"data: []\n\n", b"data: \xff\n\n"]
)
async def test_invalid_wire_frames_fail_closed(raw):
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=raw))
    ) as http:
        assert result(await collect(http)).stop_reason == "error"


@pytest.mark.asyncio
async def test_discovery_body_is_bounded(monkeypatch):
    module = importlib.import_module("app.llm.anthropic_client")
    monkeypatch.setattr(module, "_MAX_JSON_RESPONSE_BYTES", 5)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b'{"data":[]}')
        )
    ) as http:
        with pytest.raises(ProviderProtocolError, match="body limit"):
            await adapter(http).list_models()


@pytest.mark.asyncio
async def test_oversized_output_fails_after_text_without_retry():
    events = [
        start(),
        *block(
            0,
            {"type": "text", "text": ""},
            {"type": "text_delta", "text": "first"},
            {"type": "text_delta", "text": "x" * 17000},
        ),
        *final(),
    ]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=sse(events))
        )
    ) as http:
        received = await collect(
            http, request(max_tokens=1), max_retries=1, base_backoff=0
        )
    assert result(received).stop_reason == "error"
    assert "completion limit" in result(received).error
    assert not any(e.type == "retry" for e in received)


@pytest.mark.asyncio
async def test_native_health_probe_and_public_credential_masking(tmp_path, monkeypatch):
    from app.llm.provider_service import ProviderRuntimeService
    from app.settings import ProviderProfileCreate, SettingsService, SettingsStore

    service = SettingsService(
        SettingsStore(tmp_path / "settings.db"), MemorySecretStore()
    )
    profile = service.create_provider(
        ProviderProfileCreate(
            name="Anthropic",
            kind="anthropic",
            model="claude-haiku-4-5",
            api_key="fixture-anthropic-key",
        )
    )
    assert profile.api_key_configured
    assert "fixture-anthropic-key" not in profile.model_dump_json()
    paths = []

    def handler(req):
        paths.append(req.url.path)
        if req.url.path.endswith("models"):
            return httpx.Response(
                200,
                json={
                    "data": [{"id": "claude-haiku-4-5", "display_name": "Haiku"}],
                    "has_more": False,
                },
            )
        return httpx.Response(200, content=sse(text_events()))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        monkeypatch.setattr(
            "app.llm.provider_service.build_provider_client",
            lambda *args, **kwargs: adapter(http),
        )
        tested = await ProviderRuntimeService(service).test_provider(profile.id)
    assert tested.ok and tested.inference_verified
    assert paths == ["/v1/models", "/v1/messages"]
    assert service.get_provider_profile(profile.id).last_health.value == "healthy"


@pytest.mark.asyncio
async def test_duplicate_tool_ids_cannot_dispatch_twice():
    tool = {
        "type": "tool_use",
        "id": "duplicate",
        "name": "echo",
        "input": {"text": "hi"},
    }
    events = [start(), *block(0, tool), *block(1, tool), *final("tool_use")]
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=sse(events))
        )
    ) as http:
        assert result(await collect(http)).stop_reason == "error"


@pytest.mark.asyncio
async def test_discovery_budget_applies_across_pages(monkeypatch):
    module = importlib.import_module("app.llm.anthropic_client")
    monkeypatch.setattr(module, "_MAX_CATALOG_BYTES", 200)

    def handler(req):
        cursor = req.url.params.get("after_id", "start")
        return httpx.Response(
            200,
            json={
                "data": [{"id": cursor + "x", "display_name": "Name"}],
                "last_id": cursor + "x",
                "has_more": True,
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(ProviderProtocolError, match="catalog"):
            await adapter(http).list_models()
