"""One initialised connection to an MCP server: list its tools, call one.

The session is the same over every transport. A reader task matches each
response to the request waiting for it; a request that runs out of time, or
whose caller is stopped, is cancelled at the server too
(``notifications/cancelled``). When the connection ends, every request still
waiting fails at once rather than at its timeout.

Flow asks for nothing from the server's side (no sampling, no roots, no
elicitation), so a server can only answer what Flow asks.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import logging
from collections.abc import AsyncIterator
from typing import Any, Protocol

from .protocol import (
    CLIENT_INFO,
    MAX_TOOLS,
    METHOD_NOT_FOUND,
    PROTOCOL_VERSION,
    SUPPORTED_VERSIONS,
    CallResult,
    McpClosed,
    McpError,
    McpTimeout,
    McpTool,
    Message,
    SessionEnded,
    error_of,
    error_response,
    notification,
    parse_call_result,
    parse_tool,
    request,
    response,
)

logger = logging.getLogger(__name__)

#: How long ``initialize`` and ``tools/list`` may take.
REQUEST_TIMEOUT_S = 30.0
#: How long one tool call may take unless its caller says otherwise.
CALL_TIMEOUT_S = 120.0
#: How long telling a server something (a cancellation, an answer) may take.
_NOTICE_TIMEOUT_S = 5.0


class Transport(Protocol):
    @property
    def alive(self) -> bool: ...

    async def start(self) -> None: ...

    async def send(
        self, message: Message, *, timeout_s: float | None = None
    ) -> None: ...

    def messages(self) -> AsyncIterator[Message]: ...

    async def close(self) -> None: ...

    def kill(self) -> None: ...


class Connection(Protocol):
    """What the manager uses: a session over a transport, or a server running
    inside Flow (mcp/inprocess.py)."""

    @property
    def alive(self) -> bool: ...

    @property
    def instructions(self) -> str: ...

    async def open(self) -> None: ...

    async def list_tools(self) -> list[McpTool]: ...

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_s: float = CALL_TIMEOUT_S
    ) -> CallResult: ...

    async def close(self) -> None: ...

    def kill(self) -> None: ...


class ClientSession:
    def __init__(
        self,
        transport: Transport,
        *,
        name: str = "server",
        request_timeout_s: float = REQUEST_TIMEOUT_S,
        start_timeout_s: float | None = None,
    ) -> None:
        self._transport = transport
        self._name = name
        self._timeout = request_timeout_s
        #: How long the server may take to be there at all.
        self._start_timeout = start_timeout_s or request_timeout_s
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future[dict[str, Any]]] = {}
        self._reader: asyncio.Task[None] | None = None
        self._open = False
        self.protocol_version = PROTOCOL_VERSION
        self.server_name = ""
        self._instructions = ""
        #: The server said its tools changed since they were listed.
        self.tools_changed = False

    @property
    def alive(self) -> bool:
        return self._open and self._transport.alive and not self._reader_ended

    @property
    def _reader_ended(self) -> bool:
        # A reader that stopped (a line over the limit, a broken stream) leaves
        # nothing to answer a request: the session is over, not merely quiet.
        return self._reader is not None and self._reader.done()

    @property
    def instructions(self) -> str:
        return self._instructions

    async def open(self) -> None:
        if self._open:
            return
        await self._transport.start()
        self._reader = asyncio.create_task(self._read())
        result = await self._request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            },
            timeout_s=self._start_timeout,
        )
        version = result.get("protocolVersion")
        if version not in SUPPORTED_VERSIONS:
            await self.close()
            raise McpError(
                f"{self._name} speaks MCP version {str(version)[:20]}, "
                "which Flow does not."
            )
        self.protocol_version = str(version)
        setter = getattr(self._transport, "set_protocol_version", None)
        if callable(setter):
            setter(self.protocol_version)
        info = result.get("serverInfo")
        if isinstance(info, dict) and isinstance(info.get("name"), str):
            self.server_name = info["name"][:200]
        instructions = result.get("instructions")
        if isinstance(instructions, str):
            self._instructions = instructions[:2_000]
        try:
            await self._transport.send(
                notification("notifications/initialized"), timeout_s=self._timeout
            )
        except TimeoutError:
            raise McpTimeout(
                f"{self._name} did not take initialized in {self._timeout:g} s."
            ) from None
        self._open = True

    async def list_tools(self) -> list[McpTool]:
        # Before asking: a change the server reports while it answers counts.
        self.tools_changed = False
        tools: list[McpTool] = []
        cursor: str | None = None
        for _ in range(50):
            params = {"cursor": cursor} if cursor else {}
            result = await self._request("tools/list", params, timeout_s=self._timeout)
            items = result.get("tools")
            for item in items if isinstance(items, list) else []:
                tool = parse_tool(item)
                if tool is not None:
                    tools.append(tool)
                if len(tools) >= MAX_TOOLS:
                    return tools
            following = result.get("nextCursor")
            if not isinstance(following, str) or not following:
                break
            cursor = following
        return tools

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_s: float = CALL_TIMEOUT_S
    ) -> CallResult:
        result = await self._request(
            "tools/call", {"name": name, "arguments": arguments}, timeout_s=timeout_s
        )
        return parse_call_result(result)

    async def close(self) -> None:
        self._open = False
        await self._transport.close()
        if self._reader is not None:
            self._reader.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reader
            self._reader = None
        self._fail_pending(McpClosed(f"{self._name} was closed."))

    def kill(self) -> None:
        """End the connection now, from a stop hook; waiting calls fail."""

        self._open = False
        self._transport.kill()
        self._fail_pending(McpClosed(f"{self._name} was stopped."))

    async def _request(
        self, method: str, params: dict[str, Any], *, timeout_s: float
    ) -> dict[str, Any]:
        if not self._transport.alive or self._reader_ended:
            if getattr(self._transport, "session_ended", False):
                raise SessionEnded(f"{self._name} ended the session.")
            raise McpClosed(f"{self._name} is not running.")
        request_id = next(self._ids)
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending[request_id] = future
        try:
            await self._transport.send(
                request(request_id, method, params), timeout_s=timeout_s
            )
            async with asyncio.timeout(timeout_s):
                return await future
        except TimeoutError:
            await self._cancel(request_id, "timed out")
            raise McpTimeout(
                f"{self._name} did not answer {method} in {timeout_s:g} s."
            ) from None
        except asyncio.CancelledError:
            # The run was stopped: tell the server, without waiting long.
            with contextlib.suppress(Exception):
                await asyncio.wait_for(
                    asyncio.shield(self._cancel(request_id, "stopped")), 1
                )
            raise
        finally:
            self._pending.pop(request_id, None)

    async def _cancel(self, request_id: int, reason: str) -> None:
        if not self._transport.alive:
            return
        # TimeoutError is an OSError: a server that hangs is not waited on again.
        with contextlib.suppress(McpError, OSError):
            await self._transport.send(
                notification(
                    "notifications/cancelled",
                    {"requestId": request_id, "reason": reason},
                ),
                timeout_s=_NOTICE_TIMEOUT_S,
            )

    async def _read(self) -> None:
        try:
            async for message in self._transport.messages():
                await self._handle(message)
        except McpError as exc:
            self._fail_pending(exc)
            return
        except Exception as exc:
            logger.warning("MCP reader for %s failed", self._name, exc_info=True)
            self._fail_pending(McpClosed(f"{self._name} failed: {exc}"))
            return
        self._fail_pending(McpClosed(f"{self._name} closed the connection."))

    async def _handle(self, message: Message) -> None:
        method = message.get("method")
        if isinstance(method, str):
            if "id" in message:
                await self._answer(message["id"], method)
            elif method == "notifications/tools/list_changed":
                self.tools_changed = True
            return
        request_id = message.get("id")
        future = self._pending.get(request_id) if isinstance(request_id, int) else None
        if future is None or future.done():
            return
        error = error_of(message)
        if error is not None:
            future.set_exception(error)
            return
        result = message.get("result")
        if isinstance(result, dict):
            future.set_result(result)
        else:
            future.set_exception(
                McpError(f"{self._name} sent a result that is not an object.")
            )

    async def _answer(self, request_id: object, method: str) -> None:
        """A request from the server. Flow offers none but ping."""

        if method == "ping":
            reply = response(request_id, {})
        else:
            reply = error_response(
                request_id, METHOD_NOT_FOUND, f"Flow does not offer {method[:80]}."
            )
        with contextlib.suppress(McpError, OSError):
            await self._transport.send(reply, timeout_s=_NOTICE_TIMEOUT_S)

    def _fail_pending(self, error: McpError) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(error)


__all__ = [
    "CALL_TIMEOUT_S",
    "REQUEST_TIMEOUT_S",
    "ClientSession",
    "Connection",
    "Transport",
]
