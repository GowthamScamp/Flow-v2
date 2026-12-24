"""Calling a service's web API for a connector, and declaring its tools.

- The bearer token comes from the connector's sign-in (oauth.py). A 401 (or a
  service's own "token expired") refreshes it once and tries again.
- Throttling (429; 503 or 504 with Retry-After; Google's rate-limit 403s) waits
  as asked when that is short, at most ``RETRIES`` times. Otherwise the call
  ends saying when to try again.
- Every other failure is an ``ApiError`` in plain words, from the status and
  the service's error code and message, never its body, which can hold mail.
- Each request has a timeout. Nothing here logs a token or a body.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import math
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from ..mcp.inprocess import (
    Handler,
    InProcessServer,
    ServerTool,
    text_result,
    tool,
)
from ..mcp.protocol import CallResult
from .base import ApiError, ConnectorError, clip, get, one_line
from .oauth import ConnectorAuth

logger = logging.getLogger(__name__)

#: How long one request may take.
TIMEOUT_S = 20.0
#: The longest throttling wait Flow sits through; a longer one is reported.
MAX_WAIT_S = 10.0
#: How many times a throttled request is tried again.
RETRIES = 2
#: A reply larger than this is not read.
MAX_REPLY_BYTES = 8 * 1024 * 1024

Sleep = Callable[[float], Awaitable[None]]
Params = Mapping[str, str | int | Sequence[str]]
ToolFn = Callable[["ApiSession", dict[str, Any]], Awaitable[str]]
#: Whether a reply that is not a 401 still says the token has expired (Slack).
Expired = Callable[[httpx.Response], bool]

_RATE_REASONS = frozenset({"rateLimitExceeded", "userRateLimitExceeded"})


def retry_after(value: str | None, *, now: float | None = None) -> float | None:
    """Seconds a Retry-After header asks for: a number, or an HTTP date."""

    if not value:
        return None
    text = value.strip()
    try:
        seconds = float(text)
    except ValueError:
        try:
            moment = parsedate_to_datetime(text)
        except (TypeError, ValueError, IndexError):
            return None
        seconds = moment.timestamp() - (time.time() if now is None else now)
    if math.isnan(seconds):
        return None
    return max(0.0, min(seconds, 86_400.0))


def error_of(reply: httpx.Response) -> tuple[str, str]:
    """A failed reply's error code and message, as Graph, Google and Slack
    shape them, each short and on one line."""

    try:
        body: Any = reply.json()
    except ValueError:
        return "", ""
    error = get(body, "error")
    if isinstance(error, str):
        return one_line(error, 60), one_line(get(body, "error_description"), 200)
    if not isinstance(error, dict):
        return "", ""
    code = (
        error.get("code") if isinstance(error.get("code"), str) else error.get("status")
    )
    return one_line(code, 60), one_line(error.get("message"), 200)


def _reasons(reply: httpx.Response) -> set[str]:
    try:
        body: Any = reply.json()
    except ValueError:
        return set()
    found = get(body, "error", "errors")
    if not isinstance(found, list):
        return set()
    return {str(item.get("reason")) for item in found if isinstance(item, dict)}


def throttled(reply: httpx.Response, waits: int) -> float | None:
    """How long to wait before asking again, or None when not throttled."""

    status = reply.status_code
    asked = retry_after(reply.headers.get("retry-after"))
    if status == 429 or (status == 403 and bool(_reasons(reply) & _RATE_REASONS)):
        return asked if asked is not None else float(2**waits)
    if status in (503, 504) and asked is not None:
        return asked
    return None


def describe(service: str, reply: httpx.Response) -> str:
    """A failed reply in plain words."""

    status = reply.status_code
    code, message = error_of(reply)
    detail = message or code
    said = f": {detail}" if detail else ""
    if status == 400:
        return f"{service} could not do that{said}."
    if status == 401:
        return (
            f"{service} no longer accepts Flow's sign-in. "
            f"Sign in to {service} in Settings → Apps & connectors."
        )
    if status == 403:
        return (
            f"{service} refused{said}. Your account may not allow this, or Flow's "
            "sign-in lacks a permission it needs: signing in again can grant it."
        )
    if status == 404:
        return (
            f"{service} found nothing there{said}. The id may be wrong, or the "
            "item was moved or deleted."
        )
    if status in (409, 412):
        return f"{service} says it changed meanwhile{said}. Try again."
    if status >= 500:
        return f"{service} had a problem (HTTP {status}). Try again later."
    return f"{service} answered HTTP {status}{said}."


class ApiSession:
    """Requests for one tool call, on one HTTP client."""

    def __init__(self, api: Api, client: httpx.AsyncClient) -> None:
        self._api = api
        self._client = client

    @property
    def auth(self) -> ConnectorAuth:
        return self._api.auth

    @property
    def shown(self) -> dict[str, str]:
        return self._api.shown

    async def get(
        self,
        url: str,
        *,
        params: Params | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return await self.request("GET", url, params=params, headers=headers)

    async def post(
        self,
        url: str,
        *,
        json: object = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        return await self.request("POST", url, json=json, headers=headers)

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Params | None = None,
        json: object = None,
        headers: Mapping[str, str] | None = None,
    ) -> Any:
        """The reply's JSON (None for an empty reply), or an ``ApiError``."""

        api = self._api
        service = api.service
        token = await api.auth.access_token()
        refreshed = False
        waits = 0
        while True:
            try:
                reply = await self._client.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers={
                        "Accept": "application/json",
                        **(headers or {}),
                        "Authorization": f"Bearer {token}",
                    },
                    timeout=api.timeout_s,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
                raise ApiError(
                    f"Flow could not reach {service} ({type(exc).__name__})."
                ) from None
            except httpx.HTTPError as exc:
                late = isinstance(exc, httpx.TimeoutException)
                failed = (
                    f"{service} did not answer in {api.timeout_s:g} s."
                    if late
                    else f"Flow lost {service} meanwhile ({type(exc).__name__})."
                )
                if method == "GET":
                    raise ApiError(f"{failed} Try again.") from None
                # A send may have gone through all the same: told to try again,
                # the model would send it twice.
                raise ApiError(
                    f"{failed} It may have been done all the same: check in "
                    f"{service} before doing it again."
                ) from None
            expired = reply.status_code == 401 or (
                api.expired is not None and api.expired(reply)
            )
            if expired and not refreshed:
                refreshed = True
                token = await api.auth.refresh(token)
                continue
            wait = throttled(reply, waits)
            if wait is not None:
                if waits < RETRIES and wait <= MAX_WAIT_S:
                    waits += 1
                    await api.sleep(wait)
                    continue
                raise ApiError(
                    f"{service} is limiting how fast Flow may ask (throttled). "
                    f"Try again in {max(1, math.ceil(wait))} s."
                )
            if reply.status_code >= 400:
                raise ApiError(describe(service, reply), status=reply.status_code)
            if len(reply.content) > MAX_REPLY_BYTES:
                raise ApiError(f"{service} sent a reply too large to read.")
            if reply.status_code in (202, 204) or not reply.content.strip():
                return None
            try:
                return reply.json()
            except ValueError:
                raise ApiError(
                    f"{service} answered with something Flow could not read."
                ) from None


class Api:
    """One connector's service: its name, its sign-in, and how it is reached."""

    def __init__(
        self,
        service: str,
        auth: ConnectorAuth,
        *,
        client: httpx.AsyncClient | None = None,
        sleep: Sleep = asyncio.sleep,
        timeout_s: float = TIMEOUT_S,
        expired: Expired | None = None,
    ) -> None:
        self.service = service
        self.auth = auth
        self.sleep = sleep
        self.timeout_s = timeout_s
        self.expired = expired
        #: Item id -> the version of it the user was last shown, so what is
        #: sent is what they saw.
        self.shown: dict[str, str] = {}
        self._client = client

    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[ApiSession]:
        """A session for one tool call. Without a client given, each call has
        its own, closed when the call ends: a built-in server has no close of
        its own to hang a shared one on."""

        if self._client is not None:
            yield ApiSession(self, self._client)
            return
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self.timeout_s, connect=10.0),
            follow_redirects=False,
        ) as client:
            yield ApiSession(self, client)

    def tool(
        self,
        fn: ToolFn,
        name: str,
        description: str,
        properties: dict[str, Any],
        *,
        required: Sequence[str] = (),
        read_only: bool,
        destructive: bool = False,
        preview: ToolFn | None = None,
    ) -> ServerTool:
        """A tool of this connector's server, answered by ``fn``. ``preview``
        gives what the user must see before they allow it.

        ``fn`` returns the result's text; a ``ConnectorError`` it raises
        becomes an error result in its own words. Anything else is a bug, or
        a reply unlike the service's documentation: it is named, not raised.
        """

        def answered_by(work: ToolFn) -> Handler:
            async def handler(args: dict[str, Any]) -> CallResult:
                try:
                    async with self.session() as session:
                        text = await work(
                            session, args if isinstance(args, dict) else {}
                        )
                except ConnectorError as exc:
                    return text_result(str(exc), is_error=True)
                except Exception as exc:
                    logger.warning(
                        "%s %s failed: %s", self.service, name, type(exc).__name__
                    )
                    return text_result(
                        f"{self.service} {name} failed in Flow ({type(exc).__name__}).",
                        is_error=True,
                    )
                return text_result(clip(text, 30_000))

            return handler

        made = tool(
            name,
            description,
            properties,
            required=required,
            read_only=read_only,
            destructive=destructive,
        )(answered_by(fn))
        if preview is None:
            return made
        return replace(made, preview=answered_by(preview))


@dataclass(frozen=True)
class ConnectorSpec:
    """What a connector module gives: its provider, the scopes its tools need,
    and how to build its server."""

    provider: str
    scopes: tuple[str, ...]
    build: Callable[[Api], InProcessServer]
    expired: Expired | None = None


__all__ = [
    "MAX_WAIT_S",
    "RETRIES",
    "TIMEOUT_S",
    "Api",
    "ApiSession",
    "ConnectorSpec",
    "Params",
    "describe",
    "error_of",
    "retry_after",
    "throttled",
]
