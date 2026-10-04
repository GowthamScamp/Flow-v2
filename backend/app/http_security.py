"""Request-size enforcement and secret-safe validation responses."""

from __future__ import annotations

import re
from collections.abc import Iterable

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .audit import redact_sensitive

MAX_MUTATION_BODY = 8 * 1024 * 1024

#: ``(method, full-match path pattern, byte limit)``. A route listed here gets
#: its own ceiling instead of the app-wide one; every other route is unchanged.
RouteBodyLimit = tuple[str, "re.Pattern[str]", int]


class RequestBodyLimitMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        max_bytes: int = MAX_MUTATION_BODY,
        route_limits: Iterable[RouteBodyLimit] = (),
    ) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.route_limits = tuple(route_limits)

    def _limit_for(self, method: str, path: str) -> int:
        for route_method, pattern, limit in self.route_limits:
            if method == route_method and pattern.fullmatch(path):
                return limit
        return self.max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        method = scope.get("method")
        if scope["type"] != "http" or method not in {
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        }:
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(str(method), str(scope.get("path", "")))
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        try:
            declared = int(raw_length) if raw_length is not None else None
        except ValueError:
            await self._reject(
                scope, receive, send, limit, code="invalid_content_length", status=400
            )
            return
        if declared is not None and declared < 0:
            await self._reject(
                scope, receive, send, limit, code="invalid_content_length", status=400
            )
            return
        if declared is not None and declared > limit:
            await self._reject(scope, receive, send, limit)
            return

        # Buffer mutation bodies before dispatch. Limiting only inside a wrapped
        # receive lets a DELETE/POST endpoint that ignores its body perform its
        # side effect without ever observing an oversized chunked request. It can
        # also discover the overflow after response headers were already sent.
        # A bounded pre-read avoids both failure modes.
        chunks: list[bytes] = []
        consumed = 0
        while True:
            message = await receive()
            message_type = message.get("type")
            if message_type == "http.disconnect":
                return
            if message_type != "http.request":
                continue
            body = message.get("body", b"")
            consumed += len(body)
            if consumed > limit:
                await self._reject(scope, receive, send, limit)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        limit: int,
        *,
        code: str = "request_too_large",
        status: int = 413,
    ) -> None:
        response = JSONResponse(
            status_code=status,
            content={
                "detail": {
                    "code": code,
                    "message": (
                        f"Request body exceeds the {limit}-byte limit."
                        if status == 413
                        else "Content-Length is invalid."
                    ),
                }
            },
        )
        await response(scope, receive, send)


async def safe_validation_error(_request: Request, exc: Exception) -> JSONResponse:
    """Exclude Pydantic's echoed input value, which may contain an API key."""
    if not isinstance(exc, RequestValidationError):
        raise exc
    errors = [
        {
            "type": error.get("type"),
            "loc": error.get("loc"),
            "msg": error.get("msg"),
        }
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=422,
        content={
            "detail": {"code": "validation_error", "errors": redact_sensitive(errors)}
        },
    )


async def safe_http_error(_request: Request, exc: Exception) -> JSONResponse:
    """Keep current REST error shapes while sanitizing details and headers."""
    if not isinstance(exc, HTTPException):
        raise exc
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": redact_sensitive(exc.detail)},
        headers={
            name: str(redact_sensitive(value, key=name))
            for name, value in (exc.headers or {}).items()
        },
    )


__all__ = [
    "MAX_MUTATION_BODY",
    "RequestBodyLimitMiddleware",
    "RouteBodyLimit",
    "safe_http_error",
    "safe_validation_error",
]
