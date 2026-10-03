"""Authenticated control plane for the process that owns the local API.

The Electron launcher needs a graceful alternative to ``ChildProcess.kill`` on
Windows. Uvicorn exposes that mechanism through ``Server.should_exit``; this
module keeps the server reference on FastAPI application state and exposes one
narrow, loopback-only endpoint that requests an orderly shutdown. Uvicorn then
runs FastAPI's lifespan teardown before the process exits.
"""

from __future__ import annotations

import ipaddress
from typing import Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.applications import Starlette

from .auth import require_desktop_control_auth


class GracefulServer(Protocol):
    """Small subset of ``uvicorn.Server`` needed by the control endpoint."""

    should_exit: bool


_SERVER_STATE_ATTRIBUTE = "_open_friday_uvicorn_server"


def attach_runtime_server(application: Starlette, server: GracefulServer) -> None:
    """Attach the process-owning server without importing Uvicorn here."""

    state = application.state
    setattr(state, _SERVER_STATE_ATTRIBUTE, server)


def detach_runtime_server(application: Starlette, server: GracefulServer) -> None:
    """Remove only the server instance installed by ``attach_runtime_server``."""

    state = application.state
    if getattr(state, _SERVER_STATE_ATTRIBUTE, None) is server:
        delattr(state, _SERVER_STATE_ATTRIBUTE)


def _runtime_server(application: object) -> GracefulServer | None:
    state = getattr(application, "state", None)
    return getattr(state, _SERVER_STATE_ATTRIBUTE, None) if state is not None else None


def _is_loopback_peer(host: str | None) -> bool:
    if not host:
        return False
    normalized = host.strip().strip("[]")
    if normalized.lower() == "localhost":
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    if address.is_loopback:
        return True
    mapped = getattr(address, "ipv4_mapped", None)
    return bool(mapped and mapped.is_loopback)


router = APIRouter(
    prefix="/api/v1/runtime",
    tags=["desktop"],
    dependencies=[Depends(require_desktop_control_auth)],
)


@router.post(
    "/shutdown",
    status_code=status.HTTP_202_ACCEPTED,
    include_in_schema=False,
)
async def request_graceful_shutdown(request: Request) -> dict[str, object]:
    """Ask the owning Uvicorn server to exit after this response completes."""

    peer = request.client.host if request.client is not None else None
    if not _is_loopback_peer(peer):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "loopback_required",
                "message": "Desktop process control is available only from loopback.",
            },
        )

    server = _runtime_server(request.app)
    if server is None:
        # Development servers launched as ``uvicorn app.main:app`` do not attach
        # an owning Server object. Fail safely rather than terminating the host
        # process through a global or signal-based fallback.
        raise HTTPException(
            status_code=503,
            detail={
                "code": "graceful_shutdown_unavailable",
                "message": (
                    "This backend was not started by the open Friday runtime launcher."
                ),
            },
        )

    already_stopping = bool(server.should_exit)
    server.should_exit = True
    return {"status": "stopping", "already_stopping": already_stopping}


__all__ = [
    "attach_runtime_server",
    "detach_runtime_server",
    "request_graceful_shutdown",
    "router",
]
