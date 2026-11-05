"""A client that has gone ends its socket quietly (B-182).

A failed send marks the socket closed and the run carries on without a client, so
the next read must be an ordinary disconnect and not a crash in the server's log.
"""

from __future__ import annotations

import pytest
from fastapi import WebSocket, WebSocketDisconnect

from app.ws import _next_frame

_SCOPE = {"type": "websocket", "path": "/", "headers": []}


def _socket(*frames: dict[str, object], gone: bool = False) -> WebSocket:
    incoming = [{"type": "websocket.connect"}, *frames]

    async def receive() -> dict[str, object]:
        return incoming.pop(0)

    async def send(message: dict[str, object]) -> None:
        if gone and message["type"] == "websocket.send":
            raise OSError("the client has gone")

    return WebSocket(_SCOPE, receive, send)


@pytest.mark.asyncio
async def test_a_frame_arrives_as_usual() -> None:
    socket = _socket({"type": "websocket.receive", "text": '{"type": "ping"}'})
    await socket.accept()

    assert await _next_frame(socket) == {"type": "ping"}


@pytest.mark.asyncio
async def test_reading_after_a_failed_send_is_a_disconnect() -> None:
    socket = _socket(gone=True)
    await socket.accept()
    with pytest.raises(WebSocketDisconnect):
        await socket.send_json({"type": "event"})

    with pytest.raises(WebSocketDisconnect):
        await _next_frame(socket)


@pytest.mark.asyncio
async def test_a_client_closing_is_a_disconnect() -> None:
    socket = _socket({"type": "websocket.disconnect", "code": 1000})
    await socket.accept()

    with pytest.raises(WebSocketDisconnect):
        await _next_frame(socket)
