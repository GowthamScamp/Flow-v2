"""Request-size enforcement and secret-safe validation responses."""

from __future__ import annotations

from typing import Any

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

MAX_MUTATION_BODY = 8 * 1024 * 1024


class RequestBodyLimitMiddleware:
    def __init__(self, app, max_bytes: int = MAX_MUTATION_BODY) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("method") not in {
            "POST",
            "PUT",
            "PATCH",
            "DELETE",
        }:
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        raw_length = headers.get(b"content-length")
        try:
            declared = int(raw_length) if raw_length is not None else None
        except ValueError:
            await self._reject(scope, receive, send, code="invalid_content_length", status=400)
            return
        if declared is not None and declared < 0:
            await self._reject(scope, receive, send, code="invalid_content_length", status=400)
            return
        if declared is not None and declared > self.max_bytes:
            await self._reject(scope, receive, send)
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
            if consumed > self.max_bytes:
                await self._reject(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        replayed = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)

    async def _reject(
        self,
        scope,
        receive,
        send,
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
                        f"Request body exceeds the {self.max_bytes}-byte limit."
                        if status == 413
                        else "Content-Length is invalid."
                    ),
                }
            },
        )
        await response(scope, receive, send)


async def safe_validation_error(
    _request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Exclude Pydantic's echoed input value, which may contain an API key."""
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
        content={"detail": {"code": "validation_error", "errors": errors}},
    )


__all__ = ["MAX_MUTATION_BODY", "RequestBodyLimitMiddleware", "safe_validation_error"]
