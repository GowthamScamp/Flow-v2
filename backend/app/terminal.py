"""The workbench terminal: the user's own shell, in a workspace, on a real PTY.

This is the person typing, not the agent, so it is the same kind of terminal
an editor opens. It still has rules: the socket is authenticated like the chat
socket, the workspace must be one the user registered, the workspace's
``terminal_access`` capability must not be denied, and the shell gets the same
credential-scrubbed environment as agent commands — the backend's launch token
and provider keys never reach anything typed here.

Protocol (JSON text frames):
  client → ``{"type": "input", "data": "…"}``,
           ``{"type": "resize", "cols": n, "rows": n}``
  server → ``{"type": "output", "data": "…"}``,
           ``{"type": "exit", "code": n | null}``,
           ``{"type": "error", "message": "…"}``
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from pathlib import Path
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from .auth import authorize_websocket, websocket_subprotocol
from .sandbox.process import scrubbed_environment
from .sandbox.pty_process import PtyProcess, pty_available, user_shell
from .services import get_settings_service
from .settings import PermissionCapability, SettingsNotFoundError, permission_preset

_log = logging.getLogger(__name__)
_MAX_INPUT_CHARS = 64 * 1024


def _terminal_allowed(workspace: Any, default_mode: Any, general: Any = None) -> bool:
    """The folder's own rule; without one, the general default, then the mode's.

    ``general`` is Settings > Permissions' defaults. A "deny" there was read by
    nothing: only a rule set on the folder itself ever closed the terminal.
    """

    capability = PermissionCapability.TERMINAL_ACCESS
    decision = workspace.permission_overrides.get(capability)
    if decision is None and (general or {}).get(capability) == "deny":
        return False
    if decision is None:
        preset = permission_preset(workspace.permission_mode or default_mode)
        decision = preset.get(capability)
    return bool(getattr(decision, "value", decision) != "deny")


async def terminal_socket(ws: WebSocket) -> None:
    allowed, close_code = await authorize_websocket(ws)
    if not allowed:
        await ws.close(code=close_code)
        return
    await ws.accept(subprotocol=websocket_subprotocol(ws))

    async def fail(message: str, code: int = 4400) -> None:
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "error", "message": message})
            await ws.close(code=code)

    if not pty_available():
        await fail("A terminal is not available on this system (pywinpty is missing).")
        return
    workspace_id = ws.query_params.get("workspace_id") or ""
    service = get_settings_service()
    try:
        workspace = await asyncio.to_thread(service.get_workspace, workspace_id)
        settings = await asyncio.to_thread(service.get_settings)
    except SettingsNotFoundError:
        await fail("This workspace is not registered.", 4404)
        return
    if not _terminal_allowed(
        workspace, settings.default_permission_mode, settings.permissions.defaults
    ):
        await fail(
            "Your settings do not allow a terminal here. Change it in Settings > "
            "Permissions & sandbox.",
            4403,
        )
        return
    folder = Path(workspace.path)
    if not await asyncio.to_thread(folder.is_dir):
        await fail(f"The workspace folder no longer exists: {folder}", 4404)
        return

    try:
        cols = max(20, min(int(ws.query_params.get("cols", "120")), 500))
        rows = max(5, min(int(ws.query_params.get("rows", "30")), 200))
    except ValueError:
        cols, rows = 120, 30
    env = {**scrubbed_environment(), "TERM": "xterm-256color", "COLORTERM": "truecolor"}
    try:
        shell = await asyncio.to_thread(
            PtyProcess.spawn, user_shell(), cwd=folder, env=env, cols=cols, rows=rows
        )
    except Exception as exc:
        _log.warning("Terminal could not start: %s", exc)
        await fail(f"The shell could not start: {exc}")
        return

    async def pump_output() -> None:
        while True:
            chunk = await shell.read()
            if chunk is None:
                break
            await ws.send_json({"type": "output", "data": chunk})
        with contextlib.suppress(Exception):
            await ws.send_json({"type": "exit", "code": shell.exit_code})
            await ws.close()

    output = asyncio.create_task(pump_output(), name="terminal-output")
    try:
        while True:
            message = await ws.receive_json()
            if not isinstance(message, dict):
                continue
            kind = message.get("type")
            if kind == "input":
                data = message.get("data")
                if isinstance(data, str) and data and len(data) <= _MAX_INPUT_CHARS:
                    await asyncio.to_thread(shell.write, data)
            elif kind == "resize":
                c, r = message.get("cols"), message.get("rows")
                if isinstance(c, int) and isinstance(r, int):
                    await asyncio.to_thread(
                        shell.resize, max(20, min(c, 500)), max(5, min(r, 200))
                    )
    except (WebSocketDisconnect, RuntimeError) as exc:
        # The tab closing is the normal way a terminal ends.
        _log.debug("Terminal socket closed: %s", type(exc).__name__)
    finally:
        output.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await output
        await shell.terminate()


__all__ = ["terminal_socket"]
