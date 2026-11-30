"""A remote server over Streamable HTTP (mcp/http.py), against a fake server
on ``httpx.MockTransport``: no network."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.mcp import http as http_module
from app.mcp.http import AuthorizationRequired, HttpTransport
from app.mcp.protocol import PROTOCOL_VERSION, McpClosed, McpError, request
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
    "url", ["http://mcp.example.com/mcp", "ftp://x", "file:///c:/x"]
)
def test_a_remote_server_must_use_https(url: str) -> None:
    with pytest.raises(McpError, match="https"):
        HttpTransport(url)


@pytest.mark.asyncio
async def test_a_local_server_may_use_plain_http() -> None:
    for url in ("http://127.0.0.1:8123/mcp", "http://localhost:8123/mcp"):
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
