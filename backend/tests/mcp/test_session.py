"""The session's own rules, over a transport the test scripts (mcp/session.py).

Each test decides what the "server" answers, so the odd cases a real process
would make hard to reach -- endless pages, answers to nobody, a reader that
breaks -- are each one line.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable

import pytest

from app.mcp.protocol import (
    METHOD_NOT_FOUND,
    McpClosed,
    McpError,
    Message,
    error_response,
    notification,
    response,
)
from app.mcp.session import ClientSession
from tests.mcp.helpers import guarded

Answer = Callable[[Message], list[Message]]


def _initialize(message: Message, **extra: object) -> list[Message]:
    return [
        response(
            message["id"],
            {
                "protocolVersion": "2025-06-18",
                "serverInfo": {"name": "scripted"},
                **extra,
            },
        )
    ]


class ScriptedTransport:
    """A transport whose server is a function: a message in, replies out."""

    def __init__(self, answer: Answer, *, initialize: Answer = _initialize) -> None:
        self.answer = answer
        self.initialize = initialize
        self.sent: list[Message] = []
        self.version: str | None = None
        self.broken: Exception | None = None
        self._inbox: asyncio.Queue[Message | None] = asyncio.Queue()
        self._alive = False

    @property
    def alive(self) -> bool:
        return self._alive

    def set_protocol_version(self, version: str) -> None:
        self.version = version

    async def start(self) -> None:
        self._alive = True

    async def send(self, message: Message, *, timeout_s: float | None = None) -> None:
        if not self._alive:
            raise McpClosed("closed")
        self.sent.append(message)
        if message.get("method") == "initialize":
            replies = self.initialize(message)
        elif "id" not in message or "method" not in message:
            # Notifications and answers to the server's requests: no reply.
            replies = []
        else:
            replies = self.answer(message)
        for reply in replies:
            self._inbox.put_nowait(reply)

    def push(self, message: Message | None) -> None:
        self._inbox.put_nowait(message)

    async def messages(self) -> AsyncIterator[Message]:
        while True:
            message = await self._inbox.get()
            if self.broken is not None:
                raise self.broken
            if message is None:
                return
            yield message

    async def close(self) -> None:
        self._alive = False
        self._inbox.put_nowait(None)

    def kill(self) -> None:
        self._alive = False
        self._inbox.put_nowait(None)

    def methods(self) -> list[str]:
        return [str(message.get("method")) for message in self.sent]


def _silent(message: Message) -> list[Message]:
    return []


async def _session(answer: Answer = _silent, **kwargs: float) -> ClientSession:
    session = ClientSession(ScriptedTransport(answer), name="scripted", **kwargs)
    await session.open()
    return session


def _transport(session: ClientSession) -> ScriptedTransport:
    transport = session._transport
    assert isinstance(transport, ScriptedTransport)
    return transport


@guarded()
async def test_the_version_is_handed_to_the_transport() -> None:
    session = await _session()

    assert _transport(session).version == "2025-06-18"
    assert _transport(session).methods() == [
        "initialize",
        "notifications/initialized",
    ]
    await session.close()


@guarded()
async def test_long_server_info_and_instructions_are_cut() -> None:
    def generous(message: Message) -> list[Message]:
        return [
            response(
                message["id"],
                {
                    "protocolVersion": "2025-03-26",
                    "serverInfo": {"name": "n" * 500},
                    "instructions": "i" * 5_000,
                },
            )
        ]

    session = ClientSession(
        ScriptedTransport(_silent, initialize=generous), name="scripted"
    )
    await session.open()

    assert len(session.server_name) == 200
    assert len(session.instructions) == 2_000
    assert session.protocol_version == "2025-03-26"
    await session.close()


@guarded()
async def test_a_version_that_is_not_text_is_refused() -> None:
    transport = ScriptedTransport(
        _silent,
        initialize=lambda message: [response(message["id"], {"protocolVersion": 2025})],
    )
    session = ClientSession(transport, name="scripted")

    with pytest.raises(McpError, match="2025"):
        await session.open()
    assert not transport.alive


@guarded()
async def test_paging_stops_after_fifty_pages() -> None:
    def endless(message: Message) -> list[Message]:
        return [
            response(
                message["id"],
                {"tools": [{"name": f"t{message['id']}"}], "nextCursor": "more"},
            )
        ]

    session = await _session(endless)

    tools = await session.list_tools()

    assert len(tools) == 50
    lists = [m for m in _transport(session).sent if m.get("method") == "tools/list"]
    assert lists[0]["params"] == {}
    assert all(m["params"] == {"cursor": "more"} for m in lists[1:])
    await session.close()


@guarded()
async def test_a_page_that_is_not_a_list_is_empty() -> None:
    session = await _session(
        lambda message: [response(message["id"], {"tools": "none", "nextCursor": 5})]
    )

    assert await session.list_tools() == []
    await session.close()


@guarded()
async def test_a_result_that_is_not_an_object_fails_the_request() -> None:
    session = await _session(
        lambda message: [{"jsonrpc": "2.0", "id": message["id"], "result": [1]}]
    )

    with pytest.raises(McpError, match="not an object"):
        await session.call_tool("t", {}, timeout_s=5)
    await session.close()


@guarded()
async def test_answers_to_nobody_are_ignored() -> None:
    def confused(message: Message) -> list[Message]:
        return [
            response("1", {"wrong": "string id"}),
            response(999, {"wrong": "unknown id"}),
            {"jsonrpc": "2.0", "id": None, "result": {}},
            notification("notifications/message", {"level": "info"}),
            response(message["id"], {"content": [{"type": "text", "text": "ok"}]}),
        ]

    session = await _session(confused)

    assert (await session.call_tool("t", {}, timeout_s=5)).text == "ok"
    assert session.alive
    await session.close()


@guarded()
async def test_a_second_answer_to_one_request_is_ignored() -> None:
    def twice(message: Message) -> list[Message]:
        return [
            response(message["id"], {"content": [{"type": "text", "text": "first"}]}),
            error_response(message["id"], -1, "second"),
        ]

    session = await _session(twice)

    assert (await session.call_tool("t", {}, timeout_s=5)).text == "first"
    assert (await session.call_tool("t", {}, timeout_s=5)).text == "first"
    await session.close()


@guarded()
async def test_a_server_request_is_refused_unless_it_is_ping() -> None:
    session = await _session()
    transport = _transport(session)

    transport.push({"jsonrpc": "2.0", "id": "a", "method": "ping"})
    transport.push({"jsonrpc": "2.0", "id": "b", "method": "roots/list"})
    transport.push({"jsonrpc": "2.0", "id": "c", "method": "x" * 500})
    for _ in range(50):
        if len(transport.sent) >= 5:
            break
        await asyncio.sleep(0.01)

    replies = transport.sent[2:]
    assert replies[0] == response("a", {})
    assert replies[1]["error"]["code"] == METHOD_NOT_FOUND
    assert "roots/list" in replies[1]["error"]["message"]
    assert len(replies[2]["error"]["message"]) < 120
    await session.close()


@guarded()
async def test_a_reader_that_breaks_fails_waiting_requests() -> None:
    session = await _session()
    transport = _transport(session)
    call = asyncio.create_task(session.call_tool("t", {}, timeout_s=30))
    await asyncio.sleep(0.05)

    transport.broken = RuntimeError("the pipe fell over")
    transport.push(None)

    with pytest.raises(McpClosed, match="the pipe fell over"):
        await call
    assert not session.alive
    await session.close()


@guarded()
async def test_a_connection_that_ends_fails_waiting_requests() -> None:
    session = await _session()
    call = asyncio.create_task(session.call_tool("t", {}, timeout_s=30))
    await asyncio.sleep(0.05)

    _transport(session).push(None)

    with pytest.raises(McpClosed, match="closed the connection"):
        await call
    await session.close()


@guarded()
async def test_a_request_when_the_transport_is_gone_fails_at_once() -> None:
    session = await _session()
    _transport(session)._alive = False

    with pytest.raises(McpClosed, match="not running"):
        await session.list_tools()
    await session.close()


@guarded()
async def test_a_timeout_sends_cancelled_with_the_request_id() -> None:
    session = await _session(request_timeout_s=0.1)

    with pytest.raises(McpError, match="tools/list"):
        await session.list_tools()

    cancel = _transport(session).sent[-1]
    assert cancel == notification(
        "notifications/cancelled", {"requestId": 2, "reason": "timed out"}
    )
    await session.close()


@guarded()
async def test_kill_fails_waiting_requests_without_waiting() -> None:
    session = await _session()
    call = asyncio.create_task(session.call_tool("t", {}, timeout_s=30))
    await asyncio.sleep(0.05)

    session.kill()

    with pytest.raises(McpClosed, match="was stopped"):
        await asyncio.wait_for(call, 1)
    assert not session.alive
    await session.close()
