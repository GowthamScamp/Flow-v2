"""Interrupted text remains durable context; provider errors remain failed runs."""

from __future__ import annotations

import asyncio
import sqlite3
from collections.abc import AsyncIterator
from contextlib import closing

import pytest

from app.agent.cancel import CancelToken
from app.agent.events import ChatMessage
from app.agent.factory import build_loop
from app.llm.base import (
    CompletionRequest,
    CompletionResult,
    StreamDone,
    StreamEvent,
    StreamTextDelta,
)
from app.llm.errors import ProviderError
from app.llm.retry import RetryPolicy, stream_with_retry
from app.memory.db import SessionStore
from app.transcript_wire import message_wire
from app.ws import _Connection


class InterruptedClient:
    name = "interrupted-fixture"

    def __init__(self, ending: str) -> None:
        self.ending = ending
        self.requests: list[CompletionRequest] = []
        self.closed = False
        self.waiting = asyncio.Event()

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamEvent]:
        self.requests.append(request)
        try:
            yield StreamTextDelta("Retain this partial answer.")
            if self.ending == "wait":
                self.waiting.set()
                await asyncio.Event().wait()
            elif self.ending == "exception":
                raise RuntimeError("unexpected transport failure")
            elif self.ending == "error":
                yield StreamDone(
                    CompletionResult(
                        message=ChatMessage(role="assistant"),
                        stop_reason="error",
                        error="Rate limited",
                        error_code="provider_rate_limited",
                    )
                )
            elif self.ending == "success":
                yield StreamDone(
                    CompletionResult(
                        message=ChatMessage(
                            role="assistant", content="Complete answer."
                        ),
                        stop_reason="end_turn",
                    )
                )
        finally:
            self.closed = True


class RecordingSocket:
    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    async def send_json(self, value: dict[str, object]) -> None:
        self.events.append(value)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("auth", "provider_authentication_failed"),
        ("rate_limited", "provider_rate_limited"),
        ("overloaded", "provider_overloaded"),
        ("context_length", "provider_context_length"),
        ("timeout", "provider_timeout"),
        ("network", "provider_connection_error"),
        ("server", "provider_server_error"),
        ("invalid_request", "provider_configuration_error"),
        ("cancelled", "provider_cancelled"),
    ],
)
async def test_typed_failure_category_survives_retry_and_agent_loop(kind, code):
    class KindClient:
        name = "typed-error-fixture"

        async def stream(self, _request):
            async def operation():
                yield StreamTextDelta("Retain.")
                raise ProviderError("Typed failure", kind=kind)

            async for event in stream_with_retry(
                operation, policy=RetryPolicy(max_retries=0), format_error=str
            ):
                yield event

    loop = build_loop(llm=KindClient())
    events = [event async for event in loop.run_turn("fail")]
    error = next(event for event in events if event.type == "error")
    assert error.code == code
    assert loop.history[-1].error_code == code
    assert loop.history[-1].incomplete is True


@pytest.mark.asyncio
async def test_an_ollama_server_error_reports_its_category():
    """Ollama's broad `ollama_error` is refined like provider_http_error is."""

    class OllamaFailure:
        name = "ollama-error-fixture"

        async def stream(self, _request):
            async def operation():
                yield StreamTextDelta("Retain.")
                raise ProviderError("HTTP 500", kind="server", code="ollama_error")

            async for event in stream_with_retry(
                operation, policy=RetryPolicy(max_retries=0), format_error=str
            ):
                yield event

    loop = build_loop(llm=OllamaFailure())
    events = [event async for event in loop.run_turn("fail")]
    error = next(event for event in events if event.type == "error")
    assert error.code == "provider_server_error"


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["error", "truncated"])
async def test_failed_stream_keeps_partial_answer_in_next_context(ending):
    client = InterruptedClient(ending)
    loop = build_loop(llm=client)
    events = [event async for event in loop.run_turn("first")]
    assert any(event.type == "error" for event in events)
    partial = loop.history[-1]
    assert partial.content == "Retain this partial answer."
    assert partial.incomplete is True
    client.ending = "success"
    _ = [event async for event in loop.run_turn("continue")]
    assert partial in client.requests[-1].messages
    assert loop.history[-1].incomplete is False


@pytest.mark.asyncio
async def test_stop_keeps_partial_without_replacing_it_with_a_marker():
    client = InterruptedClient("wait")
    loop = build_loop(llm=client)
    cancel = CancelToken()
    events = []
    async for event in loop.run_turn("stop", cancel=cancel):
        events.append(event)
        if event.type == "text_delta":
            cancel.cancel()
    assert events[-1].stopped is True
    assert loop.history[-1].content == "Retain this partial answer."
    assert loop.history[-1].incomplete is True
    assert client.closed


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", ["wait", "exception"])
async def test_unexpected_interruption_seals_partial_and_closes_transport(ending):
    client = InterruptedClient(ending)
    loop = build_loop(llm=client)
    stream = loop.run_turn("interrupt")
    # The context-meter event (2.8) precedes the model's first output.
    assert (await anext(stream)).type == "context"
    assert (await anext(stream)).type == "state"
    assert (await anext(stream)).type == "text_delta"
    if ending == "exception":
        with pytest.raises(RuntimeError):
            await anext(stream)
    else:
        task = asyncio.create_task(anext(stream))
        await client.waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    await stream.aclose()
    loop.seal_failed_turn()
    assert client.closed
    assert loop.history[-1].content == "Retain this partial answer."
    assert loop.history[-1].incomplete is True


@pytest.mark.asyncio
async def test_provider_failure_is_failed_in_database_and_terminal_event(tmp_path):
    store = SessionStore(tmp_path / "failure.db")
    session = await store.create_session("skeleton")
    socket = RecordingSocket()
    connection = _Connection(
        socket,
        build_loop(llm=InterruptedClient("error")),
        store=store,
        session_id=session,
        audit_enabled=False,
    )
    await connection.run_prompt("first")
    run = (await store.runs(session, 1))[0]
    assert (run.status, run.outcome, run.error_code) == (
        "failed",
        "error",
        "provider_rate_limited",
    )
    terminal = next(
        event for event in socket.events if event["type"] == "run_completed"
    )
    assert terminal["payload"]["status"] == "failed"
    restored = await SessionStore(tmp_path / "failure.db").messages(session)
    assert restored[-1].content == "Retain this partial answer."
    assert restored[-1].incomplete is True
    assert message_wire(restored[-1])["incomplete"] is True


@pytest.mark.asyncio
async def test_v9_upgrade_backs_up_and_preserves_partial_metadata_on_stamp_repair(
    tmp_path,
):
    path = tmp_path / "transcript.db"
    store = SessionStore(path)
    session = await store.create_session("chat")
    await store.append_many(session, [ChatMessage(role="assistant", content="old")])
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE schema_meta SET value='9' WHERE key='schema_version'")
        conn.execute("ALTER TABLE messages DROP COLUMN incomplete")
        conn.execute("ALTER TABLE messages DROP COLUMN error_code")
        previous_id = conn.execute("SELECT id FROM messages").fetchone()[0]
    reopened = SessionStore(path)
    assert len(list((tmp_path / "backups").glob("transcript-v9-*.db"))) == 1
    old = (await reopened.messages(session))[0]
    assert old.incomplete is False
    await reopened.append_many(
        session,
        [
            ChatMessage(
                role="assistant",
                content="partial",
                incomplete=True,
                error_code="provider_rate_limited",
            )
        ],
    )
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("UPDATE schema_meta SET value='9' WHERE key='schema_version'")
    restored = await SessionStore(path).messages(session)
    assert restored[-1].incomplete is True
    assert restored[-1].error_code == "provider_rate_limited"
    with closing(sqlite3.connect(path)) as conn:
        assert (
            conn.execute("SELECT id FROM messages ORDER BY seq").fetchone()[0]
            == previous_id
        )
