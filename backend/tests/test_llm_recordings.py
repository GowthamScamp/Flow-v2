"""Provider-neutral recordings exercise the real agent loop without network."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.agent.content import content_text
from app.agent.events import ChatMessage, ToolCall, ToolResultEvent, Usage
from app.agent.loop import AgentLoop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamReasoningDelta,
    StreamRetry,
    StreamTextDelta,
)
from app.llm.errors import ProviderError
from app.llm.mock_client import RecordingLLMClient, ReplayLLMClient
from app.llm.recordings import ReplayInterruptedError
from app.search.corpus import CorpusSearchProvider, mona_lisa_corpus
from app.tools.base import ToolContext
from app.tools.code.read_file import ReadFileTool
from app.tools.echo import EchoTool
from app.tools.registry import ToolRegistry
from app.tools.research.web_search import WebSearchTool


class EventClient:
    def __init__(self, calls):
        self.calls = iter(calls)

    async def stream(self, request):
        for event in next(self.calls):
            if isinstance(event, Exception):
                raise event
            yield event


def answer(text="done", *, usage=None):
    return StreamDone(
        CompletionResult(ChatMessage("assistant", text), "end_turn", usage)
    )


def request():
    return CompletionRequest([ChatMessage("user", "private request body")])


@pytest.mark.asyncio
async def test_record_replay_preserves_reasoning_retry_usage_and_unknown(tmp_path):
    events = [
        StreamRetry(1, 2, 0.5, "busy"),
        StreamReasoningDelta("inspect"),
        StreamTextDelta("done"),
        answer(usage=Usage(2, 3, 5, 1)),
    ]
    path = tmp_path / "recording.json"
    recorder = RecordingLLMClient(
        EventClient([events, [answer()]]), path, provider="fixture", origin="scripted"
    )
    assert [event async for event in recorder.stream(request())] == events
    _ = [event async for event in recorder.stream(request())]
    replay = ReplayLLMClient(path)
    assert [event async for event in replay.stream(request())] == events
    unknown = [event async for event in replay.stream(request())]
    assert unknown[0].result.usage is None
    assert "private request body" not in path.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="exhausted"):
        await anext(replay.stream(request()))


def untimed(event: object) -> object:
    """An event without how long its tool took: that is measured, not recorded."""

    if isinstance(event, ToolResultEvent):
        return replace(event, duration_ms=0)
    return event


@pytest.mark.asyncio
async def test_recorded_tool_loop_runs_offline_and_keeps_pairing(tmp_path):
    calls = [
        [
            StreamDone(
                CompletionResult(
                    ChatMessage(
                        "assistant",
                        tool_calls=[ToolCall("call_1", "echo", '{"text":"hello"}')],
                    ),
                    "tool_calls",
                )
            )
        ],
        [StreamTextDelta("hello"), answer("hello")],
    ]
    path = tmp_path / "tools.json"
    registry = ToolRegistry(ToolContext())
    registry.register(EchoTool())
    recorder = RecordingLLMClient(
        EventClient(calls), path, provider="fixture", origin="scripted"
    )
    original = AgentLoop(recorder, registry, "Use echo.")
    expected = [untimed(event) async for event in original.run_turn("echo hello")]
    replay = AgentLoop(ReplayLLMClient(path), registry, "Use echo.")
    replayed = [untimed(event) async for event in replay.run_turn("echo hello")]
    assert replayed == expected
    assert replay.history == original.history


@pytest.mark.asyncio
async def test_recording_redacts_split_secrets_headers_and_account_ids(tmp_path):
    secret = "synthetic-credential-for-redaction"
    details = [
        {
            "signature": "signed-continuation",
            "account_id": "private-account",
            "headers": {"Authorization": "Bearer synthetic-credential"},
        }
    ]
    message = ChatMessage("assistant", secret, provider_reasoning_details=details)
    events = [
        StreamTextDelta(secret[:12]),
        StreamTextDelta(secret[12:]),
        StreamDone(CompletionResult(message, "end_turn")),
    ]
    path = tmp_path / "private.json"
    recorder = RecordingLLMClient(
        EventClient([events]),
        path,
        provider="fixture",
        origin="scripted",
        secrets=[secret],
    )
    assert [event async for event in recorder.stream(request())] == events
    saved = path.read_text(encoding="utf-8")
    assert secret not in saved
    assert "private-account" not in saved
    assert "Bearer synthetic-credential" not in saved
    assert "signed-continuation" in saved
    replayed = [event async for event in ReplayLLMClient(path).stream(request())]
    assert "".join(e.delta for e in replayed if e.type == "text_delta") == "[REDACTED]"


@pytest.mark.asyncio
async def test_raised_provider_error_and_partial_output_are_replayed(tmp_path):
    path = tmp_path / "failure.json"
    recorder = RecordingLLMClient(
        EventClient(
            [
                [
                    StreamTextDelta("partial"),
                    ProviderError(
                        "unavailable",
                        code="unavailable",
                        retryable=True,
                        retry_after_s=2,
                    ),
                ]
            ]
        ),
        path,
        provider="fixture",
        origin="scripted",
    )
    with pytest.raises(ProviderError, match="unavailable"):
        _ = [event async for event in recorder.stream(request())]
    stream = ReplayLLMClient(path).stream(request())
    assert (await anext(stream)).delta == "partial"
    with pytest.raises(ProviderError) as error:
        await anext(stream)
    assert error.value.code == "unavailable"
    assert error.value.retryable
    assert error.value.retry_after_s == 2


@pytest.mark.asyncio
async def test_closed_stream_is_saved_as_interrupted(tmp_path):
    path = tmp_path / "stop.json"
    recorder = RecordingLLMClient(
        EventClient([[StreamTextDelta("partial"), answer()]]),
        path,
        provider="fixture",
        origin="scripted",
    )
    stream = recorder.stream(request())
    await anext(stream)
    await stream.aclose()
    assert (
        json.loads(path.read_text(encoding="utf-8"))["calls"][0]["outcome"]
        == "interrupted"
    )
    replay = ReplayLLMClient(path).stream(request())
    await anext(replay)
    with pytest.raises(ReplayInterruptedError, match="interrupted"):
        await anext(replay)


@pytest.mark.asyncio
async def test_replay_rejects_wrong_request_shape(tmp_path):
    path = tmp_path / "shape.json"
    recorder = RecordingLLMClient(
        EventClient([[answer()]]), path, provider="fixture", origin="scripted"
    )
    _ = [event async for event in recorder.stream(request())]
    with pytest.raises(ValueError, match="request shape"):
        await anext(ReplayLLMClient(path).stream(CompletionRequest([])))


def test_invalid_or_oversized_fixture_is_rejected(tmp_path):
    path = tmp_path / "invalid.json"
    path.write_text('{"version": 999}', encoding="utf-8")
    with pytest.raises(ValueError):
        ReplayLLMClient(path)
    path.write_bytes(b" " * (8 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="size"):
        ReplayLLMClient(path)


@pytest.mark.asyncio
async def test_concurrent_calls_are_rejected_and_cancellation_is_durable(tmp_path):
    path = tmp_path / "cancelled.json"
    started = asyncio.Event()

    class WaitingClient:
        async def stream(self, request):
            yield StreamTextDelta("partial")
            started.set()
            await asyncio.Event().wait()

    recorder = RecordingLLMClient(
        WaitingClient(), path, provider="fixture", origin="scripted"
    )
    stream = recorder.stream(request())
    await anext(stream)
    with pytest.raises(ValueError, match="active call"):
        await anext(recorder.stream(request()))
    waiting = asyncio.create_task(anext(stream))
    await started.wait()
    waiting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["calls"][0]["outcome"] == "interrupted"


@pytest.mark.asyncio
async def test_failed_publish_preserves_prior_fixture(tmp_path, monkeypatch):
    path = tmp_path / "atomic.json"
    recorder = RecordingLLMClient(
        EventClient([[answer("first")], [answer("second")]]),
        path,
        provider="fixture",
        origin="scripted",
    )
    _ = [event async for event in recorder.stream(request())]
    prior = path.read_bytes()

    def fail_replace(*args):
        raise OSError("fixture disk failure")

    monkeypatch.setattr("app.llm.recordings.os.replace", fail_replace)
    with pytest.raises(OSError, match="fixture disk failure"):
        _ = [event async for event in recorder.stream(request())]
    assert path.read_bytes() == prior
    assert list(tmp_path.iterdir()) == [path]


class _ThenAnswered:
    """A recording replayed as recorded, then one plain answer if asked again."""

    def __init__(self, replay: ReplayLLMClient) -> None:
        self.replay = replay
        self.served = 0
        self.extra: list[CompletionRequest] = []

    async def stream(self, request):
        self.served += 1
        if self.served <= len(self.replay.recording.calls):
            async for event in self.replay.stream(request):
                yield event
            return
        self.extra.append(request)
        yield answer("The fixture answer.")


def _ends_without_an_answer(replay: ReplayLLMClient) -> bool:
    done = [
        event for event in replay.recording.calls[-1].events if event.type == "done"
    ]
    if not done:
        return False
    result = done[-1].result
    return (
        result.stop_reason == "end_turn"
        and not result.message.tool_calls
        and not content_text(result.message.content).strip()
    )


@pytest.mark.asyncio
async def test_committed_provider_fixtures_drive_agent_loop(tmp_path, monkeypatch):
    fixtures = Path(__file__).parent / "fixtures" / "llm"
    paths = sorted(fixtures.glob("*.json"))
    assert paths, "committed provider recordings must exist"
    (tmp_path / "sample.py").write_text(
        "def add(a, b):\n    return a + b\n", encoding="utf-8"
    )

    def deny_network(*args, **kwargs):
        raise AssertionError("recording replay must not access the network")

    monkeypatch.setattr("socket.socket.connect", deny_network)
    for path in paths:
        replay = ReplayLLMClient(path)
        registry = ToolRegistry(
            ToolContext(
                workspace_dir=tmp_path,
                search_provider=CorpusSearchProvider(mona_lisa_corpus())
                if path.stem == "ollama-research"
                else None,
            )
        )
        tools = {
            tool.name: tool for tool in (EchoTool(), ReadFileTool(), WebSearchTool())
        }
        for name in replay.recording.calls[0].request.tools:
            registry.register(tools[name])
        client = _ThenAnswered(replay)
        loop = AgentLoop(client, registry, "You are a fixture test assistant.")
        events = [event async for event in loop.run_turn("Run the fixture scenario.")]
        assert events[-1].type == "turn_end", path.name
        # A recorded reply that only thought (ollama-reasoning: the model spent
        # its whole budget reasoning) is asked for once more (B-125); every
        # other recording ends exactly where the real turn did.
        assert len(client.extra) == (1 if _ends_without_an_answer(replay) else 0), (
            path.name
        )
        errors = [event for event in events if event.type == "error"]
        assert bool(errors) == path.stem.endswith("-error"), path.name
        if path.stem.endswith(("-code", "-research")):
            assert any(event.type == "tool_call" for event in events), path.name
            tool_messages = [m for m in loop.history if m.role == "tool"]
            assert tool_messages, path.name
        if path.stem.endswith("-reasoning"):
            assert any(event.type == "reasoning_delta" for event in events), path.name
        if path.stem.endswith("-research"):
            assert "limited sources" in (loop.history[-1].content or "").lower()
