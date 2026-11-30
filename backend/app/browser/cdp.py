"""A minimal Chrome DevTools Protocol client over one websocket.

Enough to drive the Edge Flow starts, and no more (no Playwright, PLAN §4):

- one websocket to the browser endpoint read from ``DevToolsActivePort``;
- flattened target sessions: a tab attached with ``Target.attachToTarget``
  and ``flatten: true`` is spoken to over the same socket, its messages
  carrying a ``sessionId``;
- each command gets an id and a future; its answer or its error resolves it,
  and a command that is not answered in time raises ``CdpTimeoutError``;
- events go to subscribers by method and session, or to one ``wait_for``;
- incoming messages are bounded in size: a page cannot make Flow read an
  unlimited message;
- ``interrupt`` fails every command in flight at once (the stop key), and
  ``close`` ends the socket and fails whatever was still waiting.

Handlers run on the reader task and must not block: they note the event or
start a task of their own.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
from collections.abc import Callable
from typing import Any

from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed, WebSocketException

from .errors import (
    BrowserClosedError,
    BrowserError,
    BrowserStoppedError,
    CdpError,
    CdpTimeoutError,
)

logger = logging.getLogger(__name__)

#: The largest message Flow reads from the browser: a full accessibility tree
#: of a long page, or a screenshot, fits well inside it.
MAX_MESSAGE_BYTES = 64 * 1024 * 1024
#: How long a command waits for its answer unless the caller says otherwise.
DEFAULT_TIMEOUT_S = 30.0

#: An event's params, handed to a subscriber.
EventHandler = Callable[[dict[str, Any]], None]
_Key = tuple[str, str | None]


class CdpClient:
    """One DevTools connection: commands, answers and events."""

    def __init__(
        self, socket: ClientConnection, *, default_timeout: float = DEFAULT_TIMEOUT_S
    ) -> None:
        self._socket = socket
        self._default_timeout = default_timeout
        self._ids = itertools.count(1)
        self._pending: dict[int, tuple[str, asyncio.Future[dict[str, Any]]]] = {}
        self._handlers: dict[_Key, list[EventHandler]] = {}
        self._closed_reason: BrowserError | None = None
        self._reader = asyncio.create_task(self._read(), name="cdp-reader")

    @classmethod
    async def connect(
        cls,
        url: str,
        *,
        max_size: int = MAX_MESSAGE_BYTES,
        open_timeout: float = 10.0,
        default_timeout: float = DEFAULT_TIMEOUT_S,
    ) -> CdpClient:
        """Open the websocket at ``url`` (``ws://127.0.0.1:<port>/devtools/...``).

        No proxy (the endpoint is on this computer), no Origin header, no
        compression and no pings: the browser is local and answers or closes.
        """

        try:
            socket = await connect(
                url,
                max_size=max_size,
                open_timeout=open_timeout,
                proxy=None,
                compression=None,
                ping_interval=None,
                user_agent_header=None,
                close_timeout=2.0,
            )
        except (OSError, TimeoutError, WebSocketException) as exc:
            raise BrowserClosedError(
                f"Could not connect to Flow's browser: {exc}"
            ) from exc
        return cls(socket, default_timeout=default_timeout)

    @property
    def closed(self) -> bool:
        return self._closed_reason is not None

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        session_id: str | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """Send one command and wait for its result.

        Raises CdpError for an error answer, CdpTimeoutError when none comes in
        time, BrowserClosedError when the connection is gone, and
        BrowserStoppedError when ``interrupt`` was called meanwhile.
        """

        if self._closed_reason is not None:
            raise _fresh(self._closed_reason)
        message_id = next(self._ids)
        message: dict[str, Any] = {"id": message_id, "method": method}
        message["params"] = params or {}
        if session_id is not None:
            message["sessionId"] = session_id
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )
        self._pending[message_id] = (method, future)
        try:
            try:
                await self._socket.send(json.dumps(message, separators=(",", ":")))
            except ConnectionClosed as exc:
                raise self._close_with(
                    BrowserClosedError("Flow's browser closed its connection.")
                ) from exc
            limit = self._default_timeout if timeout_s is None else timeout_s
            try:
                async with asyncio.timeout(limit):
                    return await future
            except TimeoutError:
                raise CdpTimeoutError(
                    f"{method} got no answer in {limit:g} s."
                ) from None
        finally:
            self._pending.pop(message_id, None)

    def on(
        self, method: str, handler: EventHandler, *, session_id: str | None = None
    ) -> Callable[[], None]:
        """Call ``handler`` for each ``method`` event (of that session, if
        given; of the browser itself when None). Returns an unsubscribe."""

        key: _Key = (method, session_id)
        self._handlers.setdefault(key, []).append(handler)

        def off() -> None:
            handlers = self._handlers.get(key)
            if handlers and handler in handlers:
                handlers.remove(handler)
                if not handlers:
                    del self._handlers[key]

        return off

    def expect(
        self,
        method: str,
        *,
        session_id: str | None = None,
        predicate: Callable[[dict[str, Any]], bool] | None = None,
    ) -> asyncio.Future[dict[str, Any]]:
        """A future for the next ``method`` event that passes ``predicate``.

        Subscribed at once, before the caller sends the command that causes
        the event, so the event cannot slip past. Cancel the future to stop
        expecting it; ``interrupt`` and ``close`` fail it like a command.
        """

        if self._closed_reason is not None:
            raise _fresh(self._closed_reason)
        future: asyncio.Future[dict[str, Any]] = (
            asyncio.get_running_loop().create_future()
        )

        def handler(params: dict[str, Any]) -> None:
            if not future.done() and (predicate is None or predicate(params)):
                future.set_result(params)

        off = self.on(method, handler, session_id=session_id)
        waiter_id = -next(self._ids)
        self._pending[waiter_id] = ("event:" + method, future)

        def finished(done: asyncio.Future[dict[str, Any]]) -> None:
            off()
            self._pending.pop(waiter_id, None)
            if not done.cancelled():
                # Read here, so an expectation nobody awaited any more does
                # not log "exception was never retrieved".
                done.exception()

        future.add_done_callback(finished)
        return future

    async def wait_for(
        self,
        method: str,
        *,
        session_id: str | None = None,
        predicate: Callable[[dict[str, Any]], bool] | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, Any]:
        """The params of the next ``method`` event that passes ``predicate``."""

        future = self.expect(method, session_id=session_id, predicate=predicate)
        limit = self._default_timeout if timeout_s is None else timeout_s
        try:
            async with asyncio.timeout(limit):
                return await future
        except TimeoutError:
            raise CdpTimeoutError(f"{method} did not arrive in {limit:g} s.") from None
        finally:
            future.cancel()

    def interrupt(self, reason: str = "Stopped.") -> int:
        """Fail every command and wait in flight with BrowserStoppedError.

        The connection stays open for what comes next. Returns how many were
        interrupted.
        """

        count = 0
        for _method, future in list(self._pending.values()):
            if not future.done():
                future.set_exception(BrowserStoppedError(reason))
                count += 1
        return count

    async def close(self) -> None:
        """Close the socket and fail anything still waiting. Idempotent."""

        self._close_with(BrowserClosedError("Flow's browser connection was closed."))
        with contextlib.suppress(Exception):
            await self._socket.close()
        if not self._reader.done():
            self._reader.cancel()
        # Waits without raising, so a cancellation of the caller is not lost.
        await asyncio.wait([self._reader], timeout=2.0)

    def _close_with(self, reason: BrowserError) -> BrowserError:
        if self._closed_reason is None:
            self._closed_reason = reason
        for _method, future in list(self._pending.values()):
            if not future.done():
                future.set_exception(_fresh(self._closed_reason))
        self._pending.clear()
        return _fresh(self._closed_reason)

    async def _read(self) -> None:
        try:
            async for raw in self._socket:
                self._receive(raw)
        except ConnectionClosed as exc:
            logger.debug("CDP connection closed: %s", exc)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("CDP reader failed", exc_info=True)
        finally:
            self._close_with(
                BrowserClosedError("Flow's browser closed its connection.")
            )

    def _receive(self, raw: str | bytes) -> None:
        try:
            message = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            logger.warning("CDP sent a message that is not JSON")
            return
        if not isinstance(message, dict):
            return
        message_id = message.get("id")
        if isinstance(message_id, int):
            entry = self._pending.get(message_id)
            if entry is None:
                return
            command, future = entry
            if future.done():
                return
            error = message.get("error")
            if isinstance(error, dict):
                future.set_exception(
                    CdpError(
                        command,
                        int(error.get("code", 0) or 0),
                        str(error.get("message", "")),
                        error.get("data"),
                    )
                )
            else:
                result = message.get("result")
                future.set_result(result if isinstance(result, dict) else {})
            return
        method = message.get("method")
        if not isinstance(method, str):
            return
        params = message.get("params")
        session = message.get("sessionId")
        key: _Key = (method, session if isinstance(session, str) else None)
        for handler in list(self._handlers.get(key, ())):
            try:
                handler(params if isinstance(params, dict) else {})
            except Exception:
                logger.warning("CDP event handler for %s failed", method, exc_info=True)


def _fresh(error: BrowserError) -> BrowserError:
    """A new exception like ``error``: one instance is never raised twice, so
    tracebacks do not pile up on it."""

    return type(error)(str(error))


__all__ = ["DEFAULT_TIMEOUT_S", "MAX_MESSAGE_BYTES", "CdpClient", "EventHandler"]
