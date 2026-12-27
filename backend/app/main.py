"""
FastAPI application entry point.

Exposes a health check, the ``/api/v2/ws`` WebSocket that drives the agent loop,
the ``/api/v1`` REST router, and — when a built frontend is present — the React
app itself.

Serving the UI from the same server is what makes the desktop build simple: the
renderer loads ``http://127.0.0.1:<port>`` and every same-origin default (the
WebSocket URL and ``/api/v1/*``) just works, with no CORS, no custom protocol,
and no dev-only proxy in the packaged app.

Run:  uvicorn app.main:app --reload
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import mimetypes
import re
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import config as config_module
from .api_apps import router as api_apps_router
from .api_chat import CANVAS_BODY_LIMIT, IMPORT_BODY_LIMIT, attachment_service
from .api_chat import router as api_chat_router
from .api_code import router as api_code_router
from .api_graph import router as api_graph_router
from .api_v1 import router as api_v1_router
from .api_v1 import stop_maintenance
from .auth import auth_required
from .codegraph.runtime import shutdown_codegraph
from .desktop_control import router as desktop_control_router
from .errors import ErrorResponse
from .http_security import (
    RequestBodyLimitMiddleware,
    RequestSecurityMiddleware,
    safe_http_error,
    safe_validation_error,
    unexpected_error,
)
from .llm.select import active_backend_name
from .logging_security import reported_failure
from .logging_setup import configure_logging, install_loop_exception_handler
from .memory.db import SessionStore
from .memory.vector import active_vector_name
from .rag.limits import LIBRARY_UPLOAD_BODY
from .research.web import default_policy, install_policy
from .run_registry import shutdown_session_runs
from .sandbox.select import active_sandbox_name
from .search.select import active_search_name
from .services import get_provider_runtime, shutdown_services
from .stall_watchdog import LoopWatchdog
from .terminal import terminal_socket
from .tools.research.fetch_page import fetch_robots
from .ws import chat_socket

#: The error responses every route may return, described in RFC 9110's words.
#: Spelled out rather than taken from ``http.HTTPStatus``: Python 3.13 renamed
#: 413 and 422, so the generated API client differed between the Python 3.12
#: CI tests and later ones (B-221).
ERROR_DESCRIPTIONS: dict[int, str] = {
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    409: "Conflict",
    413: "Content Too Large",
    422: "Unprocessable Content",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
}


async def _stop_connected_apps() -> None:
    """Stop the MCP servers, Flow's browser and the computer-use driver (3.0).

    Each is imported only once used, so one never used is not loaded to be told
    to stop.
    """

    if "app.mcp.runtime" in sys.modules:
        from .mcp.runtime import shutdown_mcp

        with reported_failure("stopping MCP servers"):
            await shutdown_mcp()
    if "app.browser.session" in sys.modules:
        from .browser.session import shutdown_browser

        with reported_failure("stopping Flow's browser"):
            await shutdown_browser()
    if "app.computer.desktop" in sys.modules:
        from .computer.desktop import shutdown_desktop

        with reported_failure("stopping the computer-use driver"):
            await shutdown_desktop()


async def _shut_down(preload: asyncio.Task[None]) -> None:
    """Stop everything this process started, in order.

    A step that fails is logged and the next still runs. Without that, one
    failure here left the rest alive after Flow closed: a browser, an MCP
    server, or an Ollama holding a model in memory.
    """

    async def stop_preload() -> None:
        preload.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await preload

    steps: tuple[tuple[str, Callable[[], Awaitable[None]]], ...] = (
        ("stopping the model preload", stop_preload),
        ("stopping the clean-up", stop_maintenance),
        # Reap process-owned work before closing its diagnostic handlers.
        ("stopping running tasks", shutdown_session_runs),
        ("stopping connected apps", _stop_connected_apps),
        ("stopping services", shutdown_services),
        ("stopping the code graph", shutdown_codegraph),
    )
    install_policy(None)
    for operation, step in steps:
        with reported_failure(operation):
            await step()


@asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    # A process-local run registry cannot survive a backend crash. Reconcile
    # durable non-terminal rows once, before accepting work, so Task Center never
    # reports ghost runs as active forever.
    close_logging = configure_logging(
        config_module.config.data_dir, config_module.config.log_level
    )
    restore_loop = install_loop_exception_handler(asyncio.get_running_loop())
    # Names whatever freezes the event loop, in logs/ (B-059).
    watchdog = LoopWatchdog(
        asyncio.get_running_loop(), Path(config_module.config.data_dir) / "logs"
    )
    watchdog.start()
    try:
        store = SessionStore(config_module.config.db_path)
        await store.interrupt_incomplete_runs()
        await store.interrupt_incomplete_documents()
        await store.prune_empty_sessions()
        # Deletions whose undo window ran out while the app was closed.
        if await store.purge_deleted():
            await attachment_service(store).purge_unreferenced()
        # Research reads the web politely: paced per host, robots.txt honoured,
        # pages cached in app data (ADR-030).
        install_policy(default_policy(config_module.config.data_dir, fetch_robots))
        # The selected local model loads while the window opens (ADR-036); the
        # first message then waits for nothing but the model's reading.
        preload = asyncio.create_task(get_provider_runtime().preload_selected())
        try:
            yield
        finally:
            await _shut_down(preload)
    finally:
        watchdog.stop()
        restore_loop()
        close_logging()


app = FastAPI(
    title="Flow",
    version="3.0.0-beta.1",
    description="Local-first AI coding and research workspace.",
    lifespan=_lifespan,
    responses={
        status: {"model": ErrorResponse, "description": description}
        for status, description in ERROR_DESCRIPTIONS.items()
    },
)
# A library document arrives as base64 in a JSON body and may be up to 20 MB,
# which is far past the app-wide limit. Only its two upload routes get the
# larger ceiling, derived from the document limit itself.
app.add_middleware(
    RequestBodyLimitMiddleware,
    route_limits=(
        ("POST", re.compile(r"/api/v1/documents"), LIBRARY_UPLOAD_BODY),
        ("POST", re.compile(r"/api/v1/documents/[^/]+/reindex"), LIBRARY_UPLOAD_BODY),
        # A 32 MB PDF as base64, and a long conversation exported as JSON.
        ("POST", re.compile(r"/api/v1/attachments"), IMPORT_BODY_LIMIT),
        ("POST", re.compile(r"/api/v1/sessions/import"), IMPORT_BODY_LIMIT),
        # A canvas holds up to 2 MiB of text, JSON-escaped.
        ("POST", re.compile(r"/api/v1/sessions/[^/]+/canvas"), CANVAS_BODY_LIMIT),
        ("PUT", re.compile(r"/api/v1/canvas/[^/]+"), CANVAS_BODY_LIMIT),
    ),
)
app.add_exception_handler(RequestValidationError, safe_validation_error)
app.add_exception_handler(StarletteHTTPException, safe_http_error)
app.add_exception_handler(Exception, unexpected_error)

# The packaged app is same-origin — the backend serves the very page that calls
# it — so it needs no CORS at all. Only the Vite dev server, on a different
# port, is genuinely cross-origin. Registering the permissive any-localhost rule
# unconditionally shipped a dev affordance to users: with it, any page served
# from any loopback port could read API responses. Authentication still gated
# every route, so this widened the surface rather than opening a hole, but the
# packaged build has no reason to carry it.
if not auth_required():
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

app.include_router(api_v1_router)
app.include_router(api_chat_router)
app.include_router(api_code_router)
app.include_router(api_graph_router)
app.include_router(desktop_control_router)
app.include_router(api_apps_router)


@app.get("/health")
async def health() -> dict[str, object]:
    """Liveness, version, and legacy/headless adapter diagnostics."""
    return {
        "status": "ok",
        # Settings > Diagnostics shows which backend build is answering; the
        # renderer is served by it, but can be stale after an update.
        "version": app.version,
        "adapters": {
            "llm": active_backend_name(),
            "search": active_search_name(),
            "memory": active_vector_name(),
        },
        # Asks Docker, which can take seconds to answer: not on the event loop.
        "sandbox": await asyncio.to_thread(active_sandbox_name),
    }


@app.websocket("/api/v2/ws")
async def ws_chat_v2(ws: WebSocket) -> None:
    """Flow protocol v2 with subprotocol authentication and strict envelopes."""
    await chat_socket(ws)


@app.websocket("/api/v2/terminal")
async def ws_terminal(ws: WebSocket) -> None:
    """The workbench terminal: the user's shell in a registered workspace."""
    await terminal_socket(ws)


# ---- The built frontend (desktop app / single-server deployments) -----------
# Mounted LAST, on purpose: this catch-all would otherwise shadow /health,
# /sessions, /audit, and /ws/chat. FastAPI matches routes in registration order,
# so every API route above wins.


def _frontend_dir() -> Path | None:
    """Locate a built React app, or None when only the API should be served.

    Checked in order:
      1. ``FRONTEND_DIR`` — what the packaged desktop app sets, pointing at the
         frontend copied in beside the bundled backend binary.
      2. ``../frontend/dist`` — a local `npm run build` during development.
    """
    configured = config_module.load_config().frontend_dir
    if configured:
        path = Path(configured)
        return path if (path / "index.html").is_file() else None

    local = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    return local if (local / "index.html").is_file() else None


_FRONTEND = _frontend_dir()


def _inline_script_hashes(index_html: Path) -> list[str]:
    """CSP source expressions for the inline scripts in the built shell.

    `index.html` carries one inline script: the pre-paint theme setter, which
    cannot be externalised without reintroducing a light/dark flash on every
    launch. Hashing it keeps `script-src` free of 'unsafe-inline' — which would
    otherwise hand any future injection a working execution path.

    The hashes are derived from the file at startup rather than hardcoded, so
    editing the shell cannot silently leave a stale hash behind and break boot.
    """
    try:
        html = index_html.read_text(encoding="utf-8")
    except OSError:
        return []

    hashes: list[str] = []
    # Inline scripts only: anything with a src= attribute is covered by 'self'.
    for match in re.finditer(
        r"<script\b([^>]*)>(.*?)</script\s*>", html, re.DOTALL | re.IGNORECASE
    ):
        if re.search(r"\bsrc\s*=", match.group(1), re.IGNORECASE):
            continue
        body = match.group(2)
        if not body.strip():
            continue
        digest = hashlib.sha256(body.encode("utf-8")).digest()
        hashes.append(f"'sha256-{base64.b64encode(digest).decode('ascii')}'")
    return hashes


def _build_spa_csp(index_html: Path) -> str:
    """Content Security Policy for the app shell itself.

    Nothing currently injects markup — React escapes output, the Markdown
    surface only linkifies http(s) URLs, and no code uses innerHTML — so this is
    defence in depth rather than a fix. Its real value is the egress limit: even
    if injection became possible, `default-src 'self'` denies the page any route
    for shipping a transcript or an auth token to a remote host.

    Notes on the deliberate allowances:

    * `style-src` needs 'unsafe-inline' because React sets inline style
      attributes for the context meter and plan progress bars. No equivalent
      allowance is made for script.
    * `img-src` needs `blob:` because an attachment's bytes are fetched with the
      token, which an <img> cannot send, and shown from memory. Without it no
      picture showed, the one on the approval card included (B-319). Only this
      page's own scripts can make such an address.
    * `font-src` needs `data:` because Vite inlines small font subsets as data
      URIs at build time; those bytes ship inside our own bundle.
    * `connect-src 'self'` also authorises the chat WebSocket: under CSP3 scheme
      matching, an http origin's 'self' covers ws:// to that same origin.

    Applied as a response header rather than a <meta> tag so the Vite dev
    server, which needs inline scripts and eval for HMR, is unaffected.
    """
    script_src = " ".join(["'self'", *_inline_script_hashes(index_html)])
    return (
        "default-src 'self'; "
        f"script-src {script_src}; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; "
        "font-src 'self' data:; "
        "connect-src 'self'; "
        "object-src 'none'; "
        "base-uri 'none'; "
        "form-action 'none'; "
        "frame-ancestors 'none'"
    )


# On Windows, Python takes a file's type from the registry, where another program may
# have called `.js` plain text. The page's own scripts were then refused, and the
# window stayed empty (B-320).
for _suffix, _type in {
    ".css": "text/css",
    ".html": "text/html",
    ".js": "text/javascript",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}.items():
    mimetypes.add_type(_type, _suffix)

_SPA_HEADERS: dict[str, str] = {}
if _FRONTEND is not None:
    _SPA_HEADERS = {
        "Content-Security-Policy": _build_spa_csp(_FRONTEND / "index.html"),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }

# Paths the server owns. The catch-all below must answer these with a JSON 404
# rather than the app shell; everything else is client-side routing and gets the
# shell. `full_path` arrives without its leading slash.
_RESERVED_API_PREFIXES = re.compile(r"^(api|health|ws)(/|$)")

# Paths that name another place than the bundle: from a root, a network share or a
# drive. Only looking at `\\host\share` makes Windows sign in to that host, and any web
# page can ask for this one, which needs no login. No file here has such a name.
_ELSEWHERE = re.compile(r"^[/\\]|[:\0]")

if _FRONTEND is not None:
    # Hashed asset files: safe to serve straight from disk.
    app.mount("/assets", StaticFiles(directory=_FRONTEND / "assets"), name="assets")

    @app.get("/{full_path:path}")
    async def spa(full_path: str) -> FileResponse:
        """Serve index.html for any non-API path.

        The app is a single-page client with no server-side routes, so anything
        that isn't a real file resolves to the shell and React takes over. A
        requested file that *does* exist (favicon, manifest) is served directly.
        """
        # A path under an API prefix that reached here matched no route, so it
        # does not exist. Falling through to the shell would answer 200 with
        # HTML; the client parses that as JSON, gets nothing, sees a 2xx, and
        # hands the caller `null` instead of raising — a mistyped or removed
        # endpoint would fail silently rather than loudly.
        if _RESERVED_API_PREFIXES.match(full_path):
            raise HTTPException(
                status_code=404,
                detail={"code": "not_found", "message": "No such endpoint."},
            )
        frontend = _FRONTEND
        assert frontend is not None
        # The names here stay the same from version to version, unlike the hashed
        # files under /assets, and the desktop app keeps its address between
        # launches. Without `no-cache` the window could show the page of the
        # version before an update, which asks for assets that are gone.
        headers = {**_SPA_HEADERS, "Cache-Control": "no-cache"}
        shell = frontend / "index.html"
        if not full_path or _ELSEWHERE.search(full_path):
            return FileResponse(shell, headers=headers)
        candidate = (frontend / full_path).resolve()
        # Keep the traversal guard: only serve files genuinely inside the bundle.
        if candidate.is_file() and candidate.is_relative_to(frontend):
            return FileResponse(candidate, headers=headers)
        return FileResponse(shell, headers=headers)


def frontend_is_bundled() -> bool:
    """Whether this process is also serving the UI (used by /health and tests)."""
    return _FRONTEND is not None


app.add_middleware(
    RequestSecurityMiddleware,
    headers={
        **_SPA_HEADERS,
        "Content-Security-Policy": _SPA_HEADERS.get(
            "Content-Security-Policy",
            "default-src 'none'; object-src 'none'; "
            "base-uri 'none'; frame-ancestors 'none'",
        ),
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    },
)
