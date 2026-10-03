"""Local transport authentication and browser-origin validation.

The desktop process generates a fresh token for every launch and passes it to
the backend through ``OPEN_FRIDAY_AUTH_TOKEN``. The renderer receives the token
through Electron's isolated preload bridge. HTTP uses a bearer header; modern
WebSocket clients use a dedicated subprotocol token because browsers cannot set
an Authorization header during the upgrade. A query-parameter token is never
accepted: a credential in a URL outlives the request in browser history, Referer
headers, and proxy logs.

Unauthenticated development must be explicitly enabled with
``OPEN_FRIDAY_ALLOW_NO_AUTH=1``; missing production configuration fails closed.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass
from urllib.parse import urlparse

from fastapi import Header, HTTPException, WebSocket

_WS_AUTH_PREFIX = "friday.auth."
_WS_PROTOCOLS = ("friday.v2",)


def _clean(value: str | None) -> str | None:
    value = (value or "").strip()
    return value or None


@dataclass(frozen=True)
class LocalAuthConfig:
    token: str | None
    allowed_origins: frozenset[str]
    allow_no_auth: bool = False

    @property
    def required(self) -> bool:
        return not self.allow_no_auth


def load_local_auth() -> LocalAuthConfig:
    configured = {
        value.strip().rstrip("/")
        for value in (os.getenv("OPEN_FRIDAY_ALLOWED_ORIGINS") or "").split(",")
        if value.strip()
    }
    token = _clean(os.getenv("OPEN_FRIDAY_AUTH_TOKEN"))
    allow_no_auth = (
        token is None and _clean(os.getenv("OPEN_FRIDAY_ALLOW_NO_AUTH")) == "1"
    )
    return LocalAuthConfig(
        token=token,
        allowed_origins=frozenset(configured),
        allow_no_auth=allow_no_auth,
    )


def _matches(expected: str, supplied: str | None) -> bool:
    return bool(supplied) and hmac.compare_digest(expected, supplied or "")


def _bearer(authorization: str | None) -> str | None:
    if not authorization:
        return None
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else None


def websocket_protocols(ws: WebSocket) -> tuple[str, ...]:
    raw = ws.headers.get("sec-websocket-protocol") or ""
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def websocket_subprotocol(ws: WebSocket) -> str | None:
    offered = set(websocket_protocols(ws))
    return next((protocol for protocol in _WS_PROTOCOLS if protocol in offered), None)


def _websocket_subprotocol_token(ws: WebSocket) -> str | None:
    for protocol in websocket_protocols(ws):
        if protocol.startswith(_WS_AUTH_PREFIX):
            value = protocol[len(_WS_AUTH_PREFIX) :].strip()
            return value or None
    return None


async def require_http_auth(
    authorization: str | None = Header(default=None),
) -> None:
    """FastAPI dependency for local API routes.

    No credential is required only in explicit development mode. Production
    desktop and standalone server launches always configure one.
    """

    cfg = load_local_auth()
    if not cfg.required:
        return
    supplied = _bearer(authorization)
    if not _matches(cfg.token or "", supplied):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "authentication_required",
                "message": "Valid local authentication is required.",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )


async def require_desktop_control_auth(
    authorization: str | None = Header(default=None),
) -> None:
    """Require the per-launch token for process-control endpoints.

    Normal API routes may intentionally run without authentication during
    explicit local-web development. Process-control routes are different: an
    unauthenticated HTTP request must never be able to stop the backend, even
    when ``OPEN_FRIDAY_ALLOW_NO_AUTH=1``. Packaged and standalone launches always
    configure a per-launch token before importing the application.
    """

    cfg = load_local_auth()
    if not cfg.token:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "desktop_control_unavailable",
                "message": (
                    "Desktop process control requires a configured launch token."
                ),
            },
        )
    supplied = _bearer(authorization)
    if not _matches(cfg.token, supplied):
        raise HTTPException(
            status_code=401,
            detail={
                "code": "authentication_required",
                "message": "Valid local authentication is required.",
            },
            headers={"WWW-Authenticate": "Bearer"},
        )


def origin_allowed(origin: str | None, *, cfg: LocalAuthConfig | None = None) -> bool:
    """Allow the packaged same-origin app and loopback development origins.

    Non-browser clients may omit Origin. When authentication is enabled the
    bearer token remains mandatory; without authentication, an omitted Origin
    is accepted for CLI/test clients while web origins stay loopback-only.
    """

    if origin is None:
        return True
    cfg = cfg or load_local_auth()
    normalized = origin.rstrip("/")
    if normalized in cfg.allowed_origins:
        return True
    try:
        parsed = urlparse(normalized)
    except ValueError:
        return False
    return parsed.scheme in {"http", "https"} and parsed.hostname in {
        "127.0.0.1",
        "localhost",
        "::1",
    }


async def authorize_websocket(ws: WebSocket) -> tuple[bool, int]:
    """Return ``(allowed, close_code)`` without accepting the socket."""

    cfg = load_local_auth()
    if not origin_allowed(ws.headers.get("origin"), cfg=cfg):
        return False, 4403
    if cfg.required:
        # Subprotocol first, because a browser cannot set an Authorization
        # header on an upgrade; the bearer header then covers CLI clients. The
        # retired `/ws/chat` route also honoured `?token=`. Nothing has sent
        # that since protocol v2 became the only route, and accepting it kept a
        # credential-in-a-URL path alive for no caller.
        supplied = _websocket_subprotocol_token(ws) or _bearer(
            ws.headers.get("authorization")
        )
        if not _matches(cfg.token or "", supplied):
            return False, 4401
    return True, 1000


def auth_required() -> bool:
    return load_local_auth().required


__all__ = [
    "LocalAuthConfig",
    "auth_required",
    "authorize_websocket",
    "load_local_auth",
    "origin_allowed",
    "require_desktop_control_auth",
    "require_http_auth",
    "websocket_protocols",
    "websocket_subprotocol",
]
