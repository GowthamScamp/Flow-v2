"""A remote server over Streamable HTTP (mcp/http.py), against a fake server
on ``httpx.MockTransport``: no network."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest

from app.mcp import http as http_module
from app.mcp.http import AuthorizationRequired, HttpTransport
from app.mcp.protocol import (
    PROTOCOL_VERSION,
    McpClosed,
    McpError,
    McpTimeout,
    SessionEnded,
    request,
)
from app.mcp.session import ClientSession
from tests.mcp.helpers import guarded

URL = "https://mcp.example.com/mcp"


class _Server:
    """A small Streamable HTTP server: JSON for most answers, an event stream
    for ``tools/call``, a session id at initialisation."""

    def __init__(self, *, token: str | None = None) -> None:
        self.token = token
        self.seen: list[httpx.Request] = []
        self.session_alive = True

    def bodies(self) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.seen if r.method == "POST"]

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.seen.append(req)
        if req.method == "DELETE":
            return httpx.Response(204)
        if self.token is not None and req.headers.get("authorization") != (
            f"Bearer {self.token}"
        ):
            return httpx.Response(
                401,
                headers={
                    "www-authenticate": 'Bearer resource_metadata="https://x/meta"'
                },
            )
        message = json.loads(req.content)
        method = message.get("method")
        if "id" not in message:
            return httpx.Response(202)
        if method != "initialize":
            if req.headers.get("mcp-session-id") != "session-1":
                return httpx.Response(400)
            if not self.session_alive:
                return httpx.Response(404)
        if method == "initialize":
            body = {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "serverInfo": {"name": "remote"},
                    "instructions": "Remote tools.",
                    "capabilities": {"tools": {}},
                },
            }
            return httpx.Response(
                200, json=body, headers={"mcp-session-id": "session-1"}
            )
        if method == "tools/list":
            tool = {"name": "lookup", "description": "Look up.", "inputSchema": {}}
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "result": {"tools": [tool]},
                },
            )
        if method == "tools/call":
            progress = {
                "jsonrpc": "2.0",
                "method": "notifications/progress",
                "params": {"progress": 1},
            }
            answer = {
                "jsonrpc": "2.0",
                "id": message["id"],
                "result": {"content": [{"type": "text", "text": "line one\nline two"}]},
            }
            stream = (
                f": keepalive\n\nevent: message\ndata: {json.dumps(progress)}\n\n"
                f"event: message\ndata: {json.dumps(answer)}\n\n"
            )
            return httpx.Response(
                200,
                content=stream.encode(),
                headers={"content-type": "text/event-stream"},
            )
        return httpx.Response(500)


def _transport(server: _Server, **options: Any) -> HttpTransport:
    client = httpx.AsyncClient(transport=httpx.MockTransport(server))
    return HttpTransport(URL, client=client, name="remote", **options)


@pytest.mark.asyncio
@guarded()
async def test_a_session_initialises_lists_and_calls_over_http() -> None:
    server = _Server()
    session = ClientSession(_transport(server), name="remote")
    try:
        await session.open()
        tools = await session.list_tools()
        result = await session.call_tool("lookup", {"q": "x"})
    finally:
        await session.close()

    assert session.server_name == "remote" and session.instructions == "Remote tools."
    assert [tool.name for tool in tools] == ["lookup"]
    assert result.text == "line one\nline two"
    methods = [body.get("method") for body in server.bodies()]
    assert methods == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    later = [r for r in server.seen if r.method == "POST"][1:]
    assert all(r.headers["mcp-session-id"] == "session-1" for r in later)
    assert all(r.headers["mcp-protocol-version"] == PROTOCOL_VERSION for r in later)
    assert "text/event-stream" in later[0].headers["accept"]
    # Closing ends the session on the server too.
    assert server.seen[-1].method == "DELETE"
    assert server.seen[-1].headers["mcp-session-id"] == "session-1"


@pytest.mark.asyncio
@guarded()
async def test_a_401_asks_for_a_token_and_tries_once_more_with_it() -> None:
    server = _Server(token="t0ken")
    challenges: list[str | None] = []

    async def authorize(challenge: str | None) -> str | None:
        challenges.append(challenge)
        return "t0ken" if challenge else None

    session = ClientSession(_transport(server, authorize=authorize), name="remote")
    try:
        await session.open()
        assert [tool.name for tool in await session.list_tools()] == ["lookup"]
    finally:
        await session.close()

    assert challenges == [None, 'Bearer resource_metadata="https://x/meta"']
    posts = [r for r in server.seen if r.method == "POST"]
    assert "authorization" not in posts[0].headers
    assert all(r.headers["authorization"] == "Bearer t0ken" for r in posts[1:])


@pytest.mark.asyncio
@guarded()
async def test_no_token_means_the_user_must_sign_in() -> None:
    server = _Server(token="t0ken")

    async def authorize(challenge: str | None) -> str | None:
        return None

    transport = _transport(server, authorize=authorize)
    try:
        with pytest.raises(AuthorizationRequired) as raised:
            await transport.send(request(1, "initialize", {}))
    finally:
        await transport.close()
    assert "resource_metadata" in raised.value.challenge

    bare = _transport(server)
    try:
        with pytest.raises(AuthorizationRequired):
            await bare.send(request(1, "initialize", {}))
    finally:
        await bare.close()


@pytest.mark.asyncio
@guarded()
async def test_a_session_the_server_forgot_is_over() -> None:
    server = _Server()
    transport = _transport(server)
    try:
        await transport.send(request(1, "initialize", {}))
        server.session_alive = False
        with pytest.raises(McpClosed):
            await transport.send(request(2, "tools/list", {}))
    finally:
        await transport.close()
    # Without a session left, closing does not try to end one.
    assert server.seen[-1].method == "POST"


@pytest.mark.asyncio
@guarded()
async def test_a_bad_request_before_there_is_a_session_ends_nothing() -> None:
    transport = HttpTransport(
        "https://mcp.example.com/mcp",
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(400))
        ),
        name="remote",
    )
    try:
        with pytest.raises(McpError, match="HTTP 400") as caught:
            await transport.send(request(1, "initialize", {}))
        assert not isinstance(caught.value, SessionEnded)
        assert transport.alive
    finally:
        await transport.close()


@pytest.mark.asyncio
@guarded()
async def test_an_error_status_or_a_strange_body_fails_the_request() -> None:
    def failing(req: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    def html(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>", headers={"content-type": "text/html"})

    for handler, match in ((failing, "HTTP 500"), (html, "text/html")):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        transport = HttpTransport(URL, client=client)
        try:
            with pytest.raises(McpError, match=match):
                await transport.send(request(1, "initialize", {}))
        finally:
            await transport.close()


@pytest.mark.asyncio
@guarded()
async def test_a_reply_over_the_size_limit_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(http_module, "MAX_MESSAGE_BYTES", 64)

    def big(req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": 1, "result": "x" * 200}
        )

    def big_event(req: httpx.Request) -> httpx.Response:
        body = f"data: {'x' * 200}\n\n".encode()
        return httpx.Response(
            200, content=body, headers={"content-type": "text/event-stream"}
        )

    for handler in (big, big_event):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        transport = HttpTransport(URL, client=client)
        try:
            with pytest.raises(McpError, match="larger than"):
                await transport.send(request(1, "initialize", {}))
        finally:
            await transport.close()


@pytest.mark.parametrize(
    "url",
    [
        "http://mcp.example.com/mcp",
        "ftp://x",
        "file:///c:/x",
        # Begins like this computer's address, and is another's.
        "http://localhost.example.com/mcp",
        "http://127.0.0.1.example.com/mcp",
        "http://localhost@example.com/mcp",
        "https://",
    ],
)
def test_a_remote_server_must_use_https(url: str) -> None:
    with pytest.raises(McpError, match="https"):
        HttpTransport(url)


@pytest.mark.asyncio
async def test_a_local_server_may_use_plain_http() -> None:
    for url in (
        "http://127.0.0.1:8123/mcp",
        "http://localhost:8123/mcp",
        "http://[::1]:8123/mcp",
    ):
        transport = HttpTransport(url)
        await transport.close()


@pytest.mark.asyncio
@guarded()
async def test_a_closed_or_killed_transport_sends_nothing() -> None:
    server = _Server()
    transport = _transport(server)
    transport.kill()

    assert not transport.alive
    with pytest.raises(McpClosed):
        await transport.send(request(1, "initialize", {}))
    assert [message async for message in transport.messages()] == []
    assert server.seen == []


class _Stream(httpx.AsyncByteStream):
    """An event stream that sends its events, then stays open for ever, with a
    comment now and then as real servers do."""

    def __init__(self, *events: dict[str, Any]) -> None:
        self.events = events
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for event in self.events:
            yield f"data: {json.dumps(event)}\n\n".encode()
        while True:
            await asyncio.sleep(0.01)
            yield b": keepalive\n\n"

    async def aclose(self) -> None:
        self.closed = True


def _streaming(stream: _Stream) -> Callable[[httpx.Request], httpx.Response]:
    """``_Server``, but ``tools/call`` is answered by ``stream``."""

    server = _Server()

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and json.loads(req.content)["method"] == "tools/call":
            return httpx.Response(
                200, stream=stream, headers={"content-type": "text/event-stream"}
            )
        return server(req)

    return handler


async def _open(handler: Any, **options: Any) -> ClientSession:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    session = ClientSession(
        HttpTransport(URL, client=client, name="remote", **options), name="remote"
    )
    await session.open()
    return session


@pytest.mark.asyncio
@guarded(5)
async def test_an_answer_is_used_though_the_server_keeps_the_stream_open() -> None:
    # tools/call is the second request, so its id is 2.
    stream = _Stream(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"content": [{"type": "text", "text": "done"}]},
        }
    )
    session = await _open(_streaming(stream))
    try:
        result = await session.call_tool("lookup", {}, timeout_s=60)
        assert result.text == "done"
        assert stream.closed
    finally:
        await session.close()


@pytest.mark.asyncio
@guarded(5)
async def test_a_stream_that_never_answers_ends_at_the_calls_time_limit() -> None:
    session = await _open(_streaming(_Stream()))
    try:
        with pytest.raises(McpTimeout, match=r"tools/call in 0.2 s"):
            await session.call_tool("lookup", {}, timeout_s=0.2)
    finally:
        await session.close()


@pytest.mark.asyncio
@guarded()
async def test_a_network_failure_is_an_mcp_error_the_tools_can_report() -> None:
    def down(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=req)

    with pytest.raises(McpError, match="could not reach remote: no route"):
        await _open(down)


@pytest.mark.asyncio
@guarded()
async def test_a_forgotten_session_is_not_alive_so_a_new_one_is_made() -> None:
    server = _Server()
    session = await _open(server)
    server.session_alive = False
    try:
        with pytest.raises(SessionEnded):
            await session.call_tool("lookup", {})
        assert not session.alive
    finally:
        await session.close()


@pytest.mark.asyncio
@guarded()
async def test_a_token_kept_meanwhile_is_tried_before_signing_in_again() -> None:
    server = _Server(token="first")
    kept = ["first"]
    asked: list[str | None] = []

    async def authorize(challenge: str | None) -> str | None:
        asked.append(challenge)
        return kept[0] if challenge is None else "from-the-browser"

    session = await _open(server, authorize=authorize)
    try:
        # The user signed in again in Settings while this connection was open.
        server.token = kept[0] = "second"
        assert [tool.name for tool in await session.list_tools()] == ["lookup"]
    finally:
        await session.close()
    assert asked == [None, None]
