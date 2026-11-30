"""A stand-in for a browser's DevTools endpoint: a websockets server on 127.0.0.1:0.

It answers the commands a test gives handlers for, with canned results,
records every command it was sent, and emits events when the test (or a
handler) asks. Nothing here touches a real browser or the network.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from websockets.asyncio.server import Server, ServerConnection, serve
from websockets.exceptions import ConnectionClosed

#: A handler's answer when the command should get no reply at all.
NO_REPLY: dict[str, Any] = {"__no_reply__": True}

Handler = Callable[
    [dict[str, Any], str | None],
    dict[str, Any] | Awaitable[dict[str, Any]],
]


class Fault(Exception):
    """Raised by a handler: the command is answered with a protocol error."""

    def __init__(self, message: str, code: int = -32000) -> None:
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class Call:
    method: str
    params: dict[str, Any]
    session_id: str | None


class FakeCdp:
    """One fake DevTools endpoint. ``await start()`` gives its ws URL."""

    def __init__(self) -> None:
        self.handlers: dict[str, Handler] = {}
        self.calls: list[Call] = []
        self._server: Server | None = None
        self._connections: set[ServerConnection] = set()
        self._tasks: set[asyncio.Task[None]] = set()

    async def start(self) -> str:
        self._server = await serve(
            self._serve, "127.0.0.1", 0, max_size=None, compression=None
        )
        port = next(iter(self._server.sockets)).getsockname()[1]
        return f"ws://127.0.0.1:{port}/devtools/browser/fake-browser"

    def methods(self) -> list[str]:
        return [call.method for call in self.calls]

    def sent(self, method: str) -> list[Call]:
        return [call for call in self.calls if call.method == method]

    async def emit(
        self, method: str, params: dict[str, Any], session_id: str | None = None
    ) -> None:
        message: dict[str, Any] = {"method": method, "params": params}
        if session_id is not None:
            message["sessionId"] = session_id
        text = json.dumps(message)
        for connection in list(self._connections):
            with contextlib.suppress(ConnectionClosed):
                await connection.send(text)

    async def send_raw(self, text: str) -> None:
        for connection in list(self._connections):
            with contextlib.suppress(ConnectionClosed):
                await connection.send(text)

    async def drop_connections(self) -> None:
        for connection in list(self._connections):
            await connection.close()

    async def stop(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=2)
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

    async def _serve(self, connection: ServerConnection) -> None:
        self._connections.add(connection)
        try:
            async for raw in connection:
                message = json.loads(raw)
                task = asyncio.create_task(self._answer(connection, message))
                self._tasks.add(task)
                task.add_done_callback(self._tasks.discard)
        except ConnectionClosed:
            pass
        finally:
            self._connections.discard(connection)

    async def _answer(
        self, connection: ServerConnection, message: dict[str, Any]
    ) -> None:
        method = str(message.get("method"))
        params = message.get("params") or {}
        session_id = message.get("sessionId")
        self.calls.append(Call(method, params, session_id))
        reply: dict[str, Any] = {"id": message["id"]}
        if session_id is not None:
            reply["sessionId"] = session_id
        handler = self.handlers.get(method)
        if handler is None:
            reply["error"] = {"code": -32601, "message": f"'{method}' wasn't found"}
        else:
            try:
                result = handler(params, session_id)
                if inspect.isawaitable(result):
                    result = await result
            except Fault as fault:
                reply["error"] = {"code": fault.code, "message": fault.message}
            else:
                if result is NO_REPLY:
                    return
                reply["result"] = result
        with contextlib.suppress(ConnectionClosed):
            await connection.send(json.dumps(reply))


__all__ = ["NO_REPLY", "Call", "FakeCdp", "Fault", "Handler"]
