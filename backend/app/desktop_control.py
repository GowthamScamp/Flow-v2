"""Authenticated control plane for the process that owns the local API.

The Electron launcher needs a graceful alternative to ``ChildProcess.kill`` on
Windows. Uvicorn exposes that mechanism through ``Server.should_exit``; this
module keeps the server reference on FastAPI application state and exposes one
narrow, loopback-only endpoint that requests an orderly shutdown. Uvicorn then
runs FastAPI's lifespan teardown before the process exits.

The same token-guarded, loopback-only router carries the stop key (3.0): the
shell reads ``/activity`` to hold the key only while something runs, calls
``/stop-all`` when it is pressed, and reports through ``/indicator`` whether
the "Flow is using…" indicator is really on screen.
"""

from __future__ import annotations

import ipaddress
import json
from collections.abc import AsyncGenerator, AsyncIterator
from typing import Protocol

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict
from starlette.applications import Starlette

from .auth import require_desktop_control_auth
from .run_registry import (
    ActivitySubscription,
    close_activity_subscriptions,
    subscribe_activity,
    unsubscribe_activity,
)

#: An idle stream sends a comment this often, so a dead connection is noticed.
ACTIVITY_KEEPALIVE_S = 15.0


class GracefulServer(Protocol):
    """Small subset of ``uvicorn.Server`` needed by the control endpoint."""

    should_exit: bool


_SERVER_STATE_ATTRIBUTE = "_flow_uvicorn_server"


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


def _require_loopback(request: Request) -> None:
    peer = request.client.host if request.client is not None else None
    if not _is_loopback_peer(peer):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "loopback_required",
                "message": "Desktop process control is available only from loopback.",
            },
        )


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

    _require_loopback(request)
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
                    "This backend was not started by the Flow runtime launcher."
                ),
            },
        )

    already_stopping = bool(server.should_exit)
    server.should_exit = True
    # Uvicorn waits for open responses before it exits; an activity stream
    # never ends by itself.
    close_activity_subscriptions()
    return {"status": "stopping", "already_stopping": already_stopping}


@router.post("/stop-all", include_in_schema=False)
async def stop_everything(request: Request) -> dict[str, object]:
    """The stop key: cancel every run and every driver, and clear the app in use."""

    _require_loopback(request)
    from .stop_all import stop_all

    return await stop_all()


class IndicatorState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    visible: bool


@router.post("/indicator", include_in_schema=False)
async def report_indicator(request: Request, state: IndicatorState) -> dict[str, bool]:
    """The shell says whether the "Flow is using…" indicator is on screen.

    Computer use acts only while it is (``stop_all.indicator_visible``).
    """

    _require_loopback(request)
    from .stop_all import set_indicator_visible

    set_indicator_visible(state.visible)
    return {"visible": state.visible}


async def activity_events(
    subscription: ActivitySubscription, *, keepalive_s: float = ACTIVITY_KEEPALIVE_S
) -> AsyncGenerator[str]:
    """The activity stream's events: the current state, then each change.

    A comment opens it and keeps it alive while nothing changes. It ends when
    the subscription is closed, as it is on shutdown.
    """

    yield ": flow activity\n\n"
    while not subscription.closed:
        snapshot = await subscription.next(timeout_s=keepalive_s)
        if snapshot is not None:
            yield f"data: {json.dumps(snapshot.as_dict())}\n\n"
        elif not subscription.closed:
            yield ": keep-alive\n\n"


@router.get("/activity", include_in_schema=False)
async def activity_stream(request: Request) -> StreamingResponse:
    """What Flow is doing, as an event stream of ``{busy, runs, using_app}``."""

    _require_loopback(request)
    subscription = subscribe_activity()

    async def body() -> AsyncIterator[str]:
        try:
            async for event in activity_events(subscription):
                yield event
        finally:
            unsubscribe_activity(subscription)

    return StreamingResponse(
        body(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store"},
    )


__all__ = [
    "ACTIVITY_KEEPALIVE_S",
    "activity_events",
    "attach_runtime_server",
    "detach_runtime_server",
    "request_graceful_shutdown",
    "router",
]
