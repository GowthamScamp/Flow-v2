"""A remote MCP server over Streamable HTTP (MCP 2025-06-18).

Each message is a POST to the server's one URL. The answer is either a JSON
body or an event stream of messages, which ends with the response to the
request. The server may give a session id at initialisation; every later
request carries it, with the protocol version, as the spec asks.

A server that needs sign-in answers 401 with where to sign in; the
``authorize`` callback (mcp/oauth.py) gives a token, and the request is tried
once more with it.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx

from ..settings.models import https_or_loopback
from .protocol import (
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    CallRefused,
    McpClosed,
    McpError,
    Message,
    SessionEnded,
    decode,
)

#: Gives a bearer token for the server: the 401's ``WWW-Authenticate`` header
#: (or None for the first try) in, a token out, or None to go without.
Authorize = Callable[[str | None], Awaitable[str | None]]

_SESSION_HEADER = "Mcp-Session-Id"
_VERSION_HEADER = "MCP-Protocol-Version"
#: How servers say that they do not know the session. A lone "session" is not
#: enough: a tool may have failed on a training session in a calendar.
_SESSION_LOST = re.compile(
    r"session[ _-]?id"
    r"|\b(?:no|invalid|unknown|expired|missing)"
    r"(?: (?:valid|active|such|or|and|invalid|unknown|expired|missing|mcp))* session"
    r"|session(?: (?:was|is|has|does|been|already))* "
    r"(?:not found|not exist|unknown|expired|terminated|invalid)"
    r"|server (?:is )?not (?:yet )?initiali[sz]ed"
)


class AuthorizationRequired(McpError):
    """The server needs the user to sign in first."""

    def __init__(self, challenge: str) -> None:
        super().__init__("This server needs you to sign in.")
        self.challenge = challenge


class HttpTransport:
    def __init__(
        self,
        url: str,
        *,
        authorize: Authorize | None = None,
        timeout_s: float = 60.0,
        client: httpx.AsyncClient | None = None,
        name: str = "server",
    ) -> None:
        if not https_or_loopback(url):
            raise McpError("A remote MCP server must be reached over https.")
        self._url = url
        self._authorize = authorize
        self._name = name
        self._timeout_s = timeout_s
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_s, connect=15.0), follow_redirects=False
        )
        self._session_id: str | None = None
        self._version = PROTOCOL_VERSION
        self._token: str | None = None
        self._inbox: asyncio.Queue[Message | None] = asyncio.Queue()
        self._closed = False
        self._released = False
        #: The server ended the session: nothing sent after that arrived.
        self.session_ended = False

    @property
    def alive(self) -> bool:
        return not self._closed

    def set_protocol_version(self, version: str) -> None:
        self._version = version

    async def start(self) -> None:
        if self._authorize is not None:
            self._token = await self._authorize(None)

    async def send(self, message: Message, *, timeout_s: float | None = None) -> None:
        """Send one message and read what the server answers to it.

        ``timeout_s`` bounds each try, from connecting to the end of the
        reply, however the server dribbles it; a sign-in in between has a time
        limit of its own. Raises ``TimeoutError`` when it runs out.
        """

        if self._closed:
            raise McpClosed(f"{self._name} is closed.")
        limit = self._timeout_s if timeout_s is None else timeout_s
        used = self._token
        challenge = await self._post(message, limit)
        if challenge is None:
            return
        token = await self._new_token(used, challenge)
        if token is None:
            raise AuthorizationRequired(challenge)
        self._token = token
        challenge = await self._post(message, limit)
        if challenge is not None:
            raise AuthorizationRequired(challenge)

    async def _new_token(self, refused: str | None, challenge: str) -> str | None:
        """A token to try after ``refused``: one kept meanwhile (another request
        refreshed it, or the user signed in again), else a new one."""

        if self._authorize is None:
            return None
        if refused is not None:
            kept = await self._authorize(None)
            if kept is not None and kept != refused:
                return kept
        return await self._authorize(challenge)

    async def _post(self, message: Message, limit: float) -> str | None:
        """One POST and its reply. Returns the challenge of a 401, else None."""

        # As it was sent: another call may find out first that it is over.
        session_id, method = self._session_id, message.get("method")
        try:
            async with (
                asyncio.timeout(limit),
                self._client.stream(
                    "POST",
                    self._url,
                    json=message,
                    headers=self._headers(),
                    timeout=httpx.Timeout(limit, connect=min(limit, 15.0)),
                ) as reply,
            ):
                if reply.status_code == 401:
                    return str(reply.headers.get("www-authenticate", ""))
                if reply.status_code in (400, 404) and session_id is not None:
                    # The spec says a forgotten session is a 404; many servers,
                    # the SDKs' own examples too, answer 400 instead, which is
                    # also what they say to a call with a wrong argument. That
                    # call alone has failed then: the connection is shared, and
                    # ending it would cut off what other tasks wait for. Whether
                    # the session is lost shows when the tools are listed.
                    lost = reply.status_code == 404
                    if not lost:
                        lost = await _about_session(reply)
                        if method == "tools/call":
                            raise CallRefused(
                                f"{self._name} answered HTTP 400.", about_session=lost
                            )
                    if lost or method == "tools/list":
                        self._session_id = None
                        self._closed = self.session_ended = True
                        raise SessionEnded(
                            f"{self._name} ended the session "
                            f"(HTTP {reply.status_code})."
                        )
                if reply.status_code >= 400:
                    raise McpError(f"{self._name} answered HTTP {reply.status_code}.")
                session = reply.headers.get(_SESSION_HEADER)
                if session:
                    self._session_id = session[:256]
                await self._read_reply(reply, message.get("id"))
                return None
        except (httpx.ReadTimeout, httpx.WriteTimeout) as exc:
            raise TimeoutError from exc
        except httpx.HTTPError as exc:
            raise McpError(
                f"Flow could not reach {self._name}: {str(exc) or type(exc).__name__}"
            ) from exc

    async def messages(self) -> AsyncIterator[Message]:
        while True:
            message = await self._inbox.get()
            if message is None:
                return
            yield message

    async def close(self) -> None:
        if self._released:
            return
        self._released = True
        ended, self._closed = self._closed, True
        if self._session_id is not None and not ended:
            with contextlib.suppress(httpx.HTTPError):
                await self._client.delete(self._url, headers=self._headers(), timeout=5)
        await self._inbox.put(None)
        if self._own_client:
            await self._client.aclose()

    def kill(self) -> None:
        self._closed = True
        self._inbox.put_nowait(None)

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/event-stream",
            _VERSION_HEADER: self._version,
        }
        if self._session_id is not None:
            headers[_SESSION_HEADER] = self._session_id
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _read_reply(self, reply: httpx.Response, wanted: object) -> None:
        """Hand on every message of a reply; an event stream is left once the
        answer to ``wanted`` has come, though the server may keep it open."""

        kind = reply.headers.get("content-type", "").split(";")[0].strip().lower()
        if reply.status_code == 202 or not kind:
            await reply.aread()
            return
        if kind == "application/json":
            body = await _bounded(reply)
            for message in decode(body):
                await self._inbox.put(message)
            return
        if kind == "text/event-stream":
            async for data in _events(reply):
                answered = False
                for message in decode(data):
                    await self._inbox.put(message)
                    answered = answered or (
                        wanted is not None
                        and "method" not in message
                        and message.get("id") == wanted
                    )
                if answered:
                    return
            return
        raise McpError(f"{self._name} answered with {kind[:60]}, not JSON.")


async def _about_session(reply: httpx.Response) -> bool:
    """Whether a refusal says that the session is unknown, as in "No valid
    session ID provided" or "Server not initialized"."""

    said = (await _bounded(reply)).decode("utf-8", "replace").lower()
    return _SESSION_LOST.search(said) is not None


async def _bounded(reply: httpx.Response) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in reply.aiter_bytes():
        size += len(chunk)
        if size > MAX_MESSAGE_BYTES:
            raise McpError("The server sent a reply larger than 16 MB.")
        chunks.append(chunk)
    return b"".join(chunks)


async def _events(reply: httpx.Response) -> AsyncIterator[str]:
    """The ``data`` of each event in an event stream."""

    data: list[str] = []
    size = 0
    async for line in reply.aiter_lines():
        if not line:
            if data:
                yield "\n".join(data)
            data, size = [], 0
            continue
        if line.startswith("data:"):
            piece = line[5:].removeprefix(" ")
            size += len(piece)
            if size > MAX_MESSAGE_BYTES:
                raise McpError("The server sent an event larger than 16 MB.")
            data.append(piece)
    if data:
        yield "\n".join(data)


__all__ = ["AuthorizationRequired", "Authorize", "HttpTransport"]
