"""Request-size enforcement and secret-safe validation responses."""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Iterable

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .audit import redact_sensitive
from .errors import ErrorCode, error_fields
from .logging_setup import log_context

MAX_MUTATION_BODY = 8 * 1024 * 1024

#: ``(method, full-match path pattern, byte limit)``. A route listed here gets
#: its own ceiling instead of the app-wide one; every other route is unchanged.
RouteBodyLimit = tuple[str, "re.Pattern[str]", int]


class RequestSecurityMiddleware:
    """Protect every HTTP response and correlate failures without trusting input."""

    def __init__(self, app: ASGIApp, headers: dict[str, str]) -> None:
        self.app = app
        self.headers = headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state["request_id"] = uuid.uuid4().hex
        state["security_headers"] = self.headers

        async def secured_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in self.headers.items():
                    headers[name] = value
                headers["X-Request-ID"] = state["request_id"]
                if str(scope.get("path", "")).startswith(("/api/", "/health")):
                    headers["Cache-Control"] = "no-store"
            await send(message)

        with log_context(request_id=state["request_id"]):
            await self.app(scope, receive, secured_send)


def _error_response(
    request: Request,
    *,
    status: int,
    code: object,
    message: str | None = None,
    detail: object = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
    response_headers = {
        **(headers or {}),
        **getattr(request.state, "security_headers", {}),
        "X-Request-ID": request_id,
        "Cache-Control": "no-store",
    }
    return JSONResponse(
        status_code=status,
        content={
            **error_fields(code, message),
            "request_id": request_id,
            "detail": redact_sensitive(detail),
        },
        headers=response_headers,
    )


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
        message = (
            f"Request body exceeds the {limit}-byte limit."
            if status == 413
            else "Content-Length is invalid."
        )
        response = _error_response(
            Request(scope, receive),
            status=status,
            code=code,
            message=message,
            detail={"code": code, "message": message},
        )
        await response(scope, receive, send)


async def safe_validation_error(request: Request, exc: Exception) -> JSONResponse:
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
    return _error_response(
        request,
        status=422,
        code=ErrorCode.VALIDATION_ERROR,
        detail={"code": "validation_error", "errors": errors},
    )


async def safe_http_error(request: Request, exc: Exception) -> JSONResponse:
    """Keep current REST error shapes while sanitizing details and headers."""
    if not isinstance(exc, HTTPException):
        raise exc
    detail = exc.detail
    default_code = (
        ErrorCode.NOT_FOUND if exc.status_code == 404 else ErrorCode.INTERNAL_ERROR
    )
    code = (
        detail.get("code", default_code) if isinstance(detail, dict) else default_code
    )
    message = detail.get("message") if isinstance(detail, dict) else detail
    return _error_response(
        request,
        status=exc.status_code,
        code=code,
        message=message if isinstance(message, str) else None,
        detail=detail,
        headers={
            name: str(redact_sensitive(value, key=name))
            for name, value in (exc.headers or {}).items()
        },
    )


async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    logging.getLogger("open_friday.http").error(
        "Unexpected REST failure",
        exc_info=(type(exc), exc, exc.__traceback__),
        extra={"request_id": getattr(request.state, "request_id", None)},
    )
    return _error_response(request, status=500, code=ErrorCode.INTERNAL_ERROR)


__all__ = [
    "MAX_MUTATION_BODY",
    "RequestBodyLimitMiddleware",
    "RequestSecurityMiddleware",
    "RouteBodyLimit",
    "safe_http_error",
    "safe_validation_error",
    "unexpected_error",
]
