"""Cua Driver as Flow's desktop: ``CuaDesktop`` implements ``Desktop`` (PLAN §3).

Cua Driver (MIT, a pinned Rust exe bundled with Flow) reads each window's UI
Automation tree and acts on its elements without taking the user's focus.
Flow speaks to it through its own MCP client (mcp/stdio.py, mcp/session.py);
the driver's own tools never reach the model, which sees three tools of
Flow's (tools/computer/), each decided by the permission layer first.

- **Finding it:** ``FLOW_CUA_DRIVER``, then ``sys._MEIPASS/bin``, then the
  ``bin`` folder beside Flow's executable. Never PATH: a ``cua-driver`` the
  user installed is not the one Flow vetted.
- **Starting it:** ``cua-driver mcp --direct`` (the MCP process owns the
  runtime; no daemon, no autostart, no install script). It runs in a Job
  Object (via StdioTransport), so it ends with Flow.
- **Its settings** (environment, read by the driver at start):
  - telemetry and update checks off (``CUA_TELEMETRY_ENABLED``,
    ``CUA_DRIVER_RS_TELEMETRY_ENABLED``, ``CUA_DRIVER_RS_UPDATE_CHECK``);
  - a private home under ``<data dir>/cua`` (``CUA_DRIVER_HOME`` and kin),
    so it neither reads nor writes the user's ``~/.cua-driver``;
  - ``run_script`` off and unrestricted mode refused;
  - **bounded mode** with a capability manifest that allows only the tools
    Flow wraps (``CUA_DRIVER_PERMISSION_MODE=bounded``, the manifest file and
    its approval). ``FLOW_CUA_PERMISSION_MODE=standard`` runs it in standard
    mode instead: the driver's own choice when a bounded manifest is too
    narrow for it to list windows (see the lane report).
- **Its life:** started on the first call, stopped after five idle minutes,
  killed at once by ``stop()`` (the stop key).
- **States:** a window's state is the driver's ``snapshot_id``. An element is
  addressed as ``<snapshot_id>:<index>``; an act names the state it was
  chosen from, and one that is not the window's latest is refused.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .desktop import (
    ActionName,
    ActResult,
    Element,
    ScrollDirection,
    WindowRef,
    WindowState,
)

if TYPE_CHECKING:
    from ..mcp.protocol import CallResult
    from ..mcp.session import ClientSession

logger = logging.getLogger(__name__)

#: The driver stops after this long without a call.
IDLE_S = 300.0
#: How long one driver call may take.
CALL_TIMEOUT_S = 30.0
#: The most elements one look returns.
MAX_ELEMENTS = 120
#: How many UIA nodes the driver walks for one look (it then keeps actionable
#: ones; Flow keeps at most MAX_ELEMENTS of those).
WALK_ELEMENTS = 400
EXE_NAME = "cua-driver.exe" if sys.platform == "win32" else "cua-driver"

#: The driver's tools Flow calls, and nothing else: the bounded manifest.
WRAPPED_TOOLS: tuple[str, ...] = (
    "list_windows",
    "get_window_state",
    "click",
    "double_click",
    "right_click",
    "type_text",
    "press_key",
    "hotkey",
    "scroll",
    "bring_to_front",
    "launch_app",
)
_MODIFIERS = frozenset({"ctrl", "control", "shift", "alt", "win", "cmd", "meta"})
_KEY_NAMES = {"enter": "return", "esc": "escape", "del": "delete", "control": "ctrl"}
#: ``page-down`` and ``arrow left`` are one key, not two.
_TWO_WORD_KEY = re.compile(r"\b(page|arrow)[-_ ](up|down|left|right)\b")


class DriverError(RuntimeError):
    """Cua Driver could not be found, started or answered; the message says so."""


def find_driver(
    environ: Mapping[str, str] | None = None,
    *,
    frozen_dir: str | None = None,
    exe_dir: str | None = None,
    is_file: Callable[[str], bool] = os.path.isfile,
) -> Path:
    """The bundled driver. Raises DriverError when there is none.

    ``FLOW_CUA_DRIVER`` wins when it names a file; one that names nothing is
    an error rather than a quiet fall back. PATH is never searched.
    """

    env = os.environ if environ is None else environ
    override = (env.get("FLOW_CUA_DRIVER") or "").strip().strip('"')
    if override:
        if is_file(override):
            return Path(override)
        raise DriverError(f"FLOW_CUA_DRIVER is set to {override}, which is not a file.")
    bundled = frozen_dir if frozen_dir is not None else getattr(sys, "_MEIPASS", None)
    here = exe_dir if exe_dir is not None else os.path.dirname(sys.executable)
    for folder in (bundled, here):
        if folder:
            candidate = os.path.join(folder, "bin", EXE_NAME)
            if is_file(candidate):
                return Path(candidate)
    raise DriverError(
        "Cua Driver is not installed with this copy of Flow, so computer use is "
        "unavailable."
    )


def capability_manifest(tools: Sequence[str] = WRAPPED_TOOLS) -> dict[str, Any]:
    """The bounded-mode manifest: only ``tools``, for at most a day."""

    return {
        "version": 3,
        "expires_after": "24h",
        "idle_timeout": "30m",
        "allow": {"tools": list(tools)},
    }


def driver_environment(
    home: Path, *, mode: str, manifest: Path | None
) -> dict[str, str]:
    """The environment Flow starts the driver with (see the module docstring)."""

    env = {
        "CUA_DRIVER_HOME": str(home),
        "CUA_DRIVER_RS_HOME": str(home),
        "CUA_DRIVER_LOCAL_HOME": str(home),
        "CUA_DRIVER_TELEMETRY_HOME": str(home),
        "CUA_TELEMETRY_ENABLED": "0",
        "CUA_DRIVER_RS_TELEMETRY_ENABLED": "0",
        "CUA_DRIVER_RS_UPDATE_CHECK": "0",
        "CUA_DRIVER_DISABLE_RUN_SCRIPT": "1",
        "CUA_DRIVER_DISABLE_UNRESTRICTED": "1",
        "CUA_DRIVER_PERMISSION_MODE": mode,
    }
    if mode == "bounded" and manifest is not None:
        env["CUA_DRIVER_CAPABILITY_MANIFEST_FILE"] = str(manifest)
        env["CUA_DRIVER_CAPABILITY_MANIFEST_APPROVED"] = "1"
    return env


def _mode(environ: Mapping[str, str]) -> str:
    wanted = (environ.get("FLOW_CUA_PERMISSION_MODE") or "").strip().lower()
    return "standard" if wanted == "standard" else "bounded"


def _int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _text(value: object, limit: int = 200) -> str:
    if not isinstance(value, str):
        return ""
    flat = " ".join(value.split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _key_parts(keys: str) -> list[str]:
    """``"Ctrl-S"`` -> ``["ctrl", "s"]``. A ``+`` or ``-`` that ends the text
    after another one, or stands alone, is that key: ``"ctrl++"``, ``"ctrl+-"``."""

    text = _TWO_WORD_KEY.sub(r"\1\2", keys.strip().lower())
    last: list[str] = []
    if text[-1:] in ("+", "-") and (len(text) == 1 or text[-2] in "+-"):
        text, last = text[:-1], [text[-1]]
    parts = [part.strip() for part in text.replace("-", "+").split("+")]
    return [_KEY_NAMES.get(part, part) for part in parts if part] + last


class CuaDesktop:
    """See the module docstring."""

    def __init__(
        self,
        *,
        command: Sequence[str] | None = None,
        home: Path | None = None,
        environ: Mapping[str, str] | None = None,
        extra_env: Mapping[str, str] | None = None,
        idle_s: float = IDLE_S,
        call_timeout_s: float = CALL_TIMEOUT_S,
    ) -> None:
        self._command = list(command) if command is not None else None
        self._home = home
        self._environ = os.environ if environ is None else environ
        self._extra_env = dict(extra_env or {})
        self._idle_s = idle_s
        self._call_timeout_s = call_timeout_s
        self._session: ClientSession | None = None
        #: The driver being started, which the stop key ends as well.
        self._starting: ClientSession | None = None
        self._stops = 0
        self._lock = asyncio.Lock()
        self._idle: asyncio.TimerHandle | None = None
        self._busy = 0
        self._latest: dict[str, str] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    # -- The contract (desktop.Desktop) ----------------------------------------

    async def list_windows(self) -> list[WindowRef]:
        result = await self._call("list_windows", {"on_screen_only": True})
        windows = (result.structured or {}).get("windows")
        found: list[WindowRef] = []
        for item in windows if isinstance(windows, list) else []:
            if not isinstance(item, dict) or item.get("minimized") is True:
                continue
            window_id = _int(item.get("window_id"))
            pid = _int(item.get("pid"))
            if window_id is None or pid is None or window_id <= 0 or pid <= 0:
                continue
            found.append(
                WindowRef(
                    window_id=str(window_id),
                    pid=pid,
                    hwnd=window_id if sys.platform == "win32" else None,
                    app_name=_text(item.get("app_name"), 80),
                    title=_text(item.get("title"), 200),
                )
            )
        return found

    async def window_state(
        self,
        window: WindowRef,
        *,
        find: str | None = None,
        screenshot: bool = False,
        max_elements: int = MAX_ELEMENTS,
    ) -> WindowState:
        args: dict[str, Any] = {
            "pid": window.pid,
            "window_id": int(window.window_id),
            "tree_format": "elements",
            "include_screenshot": screenshot,
            "max_elements": WALK_ELEMENTS,
        }
        if find:
            args["query"] = find[:200]
        result = await self._call("get_window_state", args)
        data = result.structured or {}
        state_id = data.get("snapshot_id")
        if not isinstance(state_id, str) or not state_id:
            raise DriverError("Cua Driver gave no state for that window.")
        limit = max(1, min(max_elements, MAX_ELEMENTS))
        elements: list[Element] = []
        raw = data.get("elements")
        rows = (
            [row for row in raw if isinstance(row, dict)]
            if isinstance(raw, list)
            else []
        )
        actionable = [
            row for row in rows if row.get("actions") or row.get("is_password") is True
        ] or rows
        for row in actionable:
            index = _int(row.get("element_index"))
            if index is None:
                continue
            if len(elements) >= limit:
                break
            secret = row.get("is_password") is True
            elements.append(
                Element(
                    index=index,
                    role=_text(row.get("role"), 40),
                    name=_text(row.get("label"), 120),
                    value="" if secret else _text(row.get("value"), 120),
                    enabled=row.get("enabled") is not False,
                    is_password=secret,
                )
            )
        truncated = len(actionable) > len(elements) or data.get("truncated") is True
        lines = [_element_line(element) for element in elements]
        png = _screenshot(result) if screenshot else None
        self._latest[window.window_id] = state_id
        return WindowState(
            window=window,
            state_id=state_id,
            elements=tuple(elements),
            text="\n".join(lines) or "(no elements Flow can act on)",
            screenshot_png=png,
            truncated=truncated,
        )

    async def act(
        self,
        window: WindowRef,
        action: ActionName,
        *,
        state_id: str,
        element: int | None = None,
        text: str | None = None,
        keys: str | None = None,
        direction: ScrollDirection | None = None,
        foreground: bool = False,
    ) -> ActResult:
        latest = self._latest.get(window.window_id)
        if latest is None or latest != state_id:
            return ActResult(
                False,
                "That state of the window is out of date. Look at the window "
                "again and act on what it shows now.",
                stale=True,
            )
        name, args = self._action(
            window, action, state_id, element, text, keys, direction
        )
        args["delivery_mode"] = "foreground" if foreground else "background"
        result = await self._call(name, args)
        data = result.structured or {}
        error = data.get("error") if isinstance(data.get("error"), dict) else {}
        code = str((error or {}).get("code") or "")
        summary = _text(data.get("summary"), 300) or _text(result.text, 300)
        if code == "background_unavailable" or (
            result.is_error and "background_unavailable" in result.text
        ):
            # Nothing was delivered: the state still stands for a retry in front.
            return ActResult(
                False,
                summary or "This app only takes that with its window in front.",
                background_unavailable=True,
            )
        # Something was delivered and the window may have changed: look again.
        self._latest.pop(window.window_id, None)
        effect = data.get("effect")
        ok = not result.is_error and effect != "refused" and not code
        if not summary:
            summary = "Done." if ok else "The app did not take that."
        if effect in ("unverifiable", "suspected_noop") and ok:
            summary += " (Flow could not confirm it worked: look again.)"
        return ActResult(ok, summary)

    async def open_app(self, name: str) -> WindowRef | None:
        result = await self._call("launch_app", {"name": name[:200]})
        data = result.structured or {}
        pid = _int(data.get("pid"))
        windows = data.get("windows")
        for item in windows if isinstance(windows, list) else []:
            if not isinstance(item, dict):
                continue
            window_id = _int(item.get("window_id"))
            owner = _int(item.get("pid")) or pid
            if window_id and owner:
                return WindowRef(
                    window_id=str(window_id),
                    pid=owner,
                    hwnd=window_id if sys.platform == "win32" else None,
                    app_name=_text(data.get("name") or item.get("app_name"), 80),
                    title=_text(item.get("title"), 200),
                )
        return None

    def stop(self) -> None:
        """The stop key: end the driver now; calls in flight fail."""

        session, self._session = self._session, None
        self._latest.clear()
        self._cancel_idle()
        self._stops += 1
        if self._starting is not None:
            self._starting.kill()
        if session is not None:
            self._retire(session)
            logger.info("Cua Driver was stopped")

    async def aclose(self) -> None:
        self._cancel_idle()
        session, self._session = self._session, None
        self._latest.clear()
        if session is not None:
            await session.close()
        # Not itself: closing when idle is one of these tasks.
        others = {task for task in self._tasks if task is not asyncio.current_task()}
        if others:
            await asyncio.wait(others, timeout=5.0)

    def _retire(self, session: ClientSession) -> None:
        """Kill a session's driver now; reap its process in the background."""

        session.kill()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(session.close())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- Running the driver ----------------------------------------------------

    @property
    def running(self) -> bool:
        return self._session is not None and self._session.alive

    def _start_command(self) -> list[str]:
        if self._command is not None:
            return [*self._command, "mcp", "--direct"]
        return [str(find_driver(self._environ)), "mcp", "--direct"]

    def _home_dir(self) -> Path:
        if self._home is not None:
            return self._home
        from ..config import config

        return config.data_dir / "cua"

    def _prepare_home(self) -> tuple[Path, Path | None, str]:
        from ..file_security import ensure_private_directory

        home = self._home_dir()
        ensure_private_directory(home)
        mode = _mode(self._environ)
        manifest: Path | None = None
        if mode == "bounded":
            manifest = home / "flow-capability-manifest.json"
            manifest.write_text(
                json.dumps(capability_manifest(), indent=1), encoding="utf-8"
            )
        return home, manifest, mode

    async def _ensure(self) -> ClientSession:
        async with self._lock:
            session = self._session
            if session is not None and session.alive:
                return session
            self._session = None
            from ..mcp.protocol import McpError
            from ..mcp.session import ClientSession
            from ..mcp.stdio import StdioTransport

            command = self._start_command()
            home, manifest, mode = await asyncio.to_thread(self._prepare_home)
            env = driver_environment(home, mode=mode, manifest=manifest)
            env.update(self._extra_env)
            transport = StdioTransport(
                command[0], command[1:], env=env, cwd=str(home), name="Cua Driver"
            )
            fresh = ClientSession(transport, name="Cua Driver")
            self._starting = fresh
            stops = self._stops
            try:
                await fresh.open()
            except asyncio.CancelledError:
                # The run was stopped while the driver started: without this
                # it ran on, with nothing left that knew of it.
                self._retire(fresh)
                raise
            except McpError as exc:
                tail = " ".join(transport.stderr_tail(3))[:300]
                await fresh.close()
                raise DriverError(
                    f"Cua Driver did not start: {exc}" + (f" ({tail})" if tail else "")
                ) from None
            finally:
                self._starting = None
            if self._stops != stops:
                # Stop was pressed before there was a process to end.
                self._retire(fresh)
                raise DriverError("Stopped: the user pressed Stop.")
            self._session = fresh
            logger.info("Cua Driver started (%s mode)", mode)
            return fresh

    async def _call(self, name: str, args: dict[str, Any]) -> CallResult:
        from ..mcp.protocol import McpClosed, McpError

        self._busy += 1
        self._cancel_idle()
        try:
            session = await self._ensure()
            try:
                result = await session.call_tool(
                    name, args, timeout_s=self._call_timeout_s
                )
            except McpClosed as exc:
                if self._session is session:
                    self._session = None
                    self._retire(session)
                raise DriverError(f"Cua Driver stopped: {exc}") from None
            except McpError as exc:
                raise DriverError(f"Cua Driver could not {name}: {exc}") from None
            if result.is_error and "capability manifest" in result.text:
                raise DriverError(
                    "Cua Driver's bounded mode refused this. If it refuses every "
                    "window, run it in standard mode (FLOW_CUA_PERMISSION_MODE="
                    "standard)."
                )
            return result
        finally:
            self._busy -= 1
            self._arm_idle()

    def _cancel_idle(self) -> None:
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None

    def _arm_idle(self) -> None:
        self._cancel_idle()
        if self._session is None or self._busy:
            return
        self._idle = asyncio.get_running_loop().call_later(
            self._idle_s, self._idle_fired
        )

    def _idle_fired(self) -> None:
        self._idle = None
        if self._busy or self._session is None:
            return
        task = asyncio.get_running_loop().create_task(self._close_idle())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _close_idle(self) -> None:
        if self._busy:
            return
        logger.info("Cua Driver stops after %g s idle", self._idle_s)
        await self.aclose()

    # -- Mapping actions -------------------------------------------------------

    def _action(
        self,
        window: WindowRef,
        action: ActionName,
        state_id: str,
        element: int | None,
        text: str | None,
        keys: str | None,
        direction: ScrollDirection | None,
    ) -> tuple[str, dict[str, Any]]:
        here: dict[str, Any] = {"pid": window.pid, "window_id": int(window.window_id)}
        token = (
            {"element_token": f"{state_id}:{element}"} if element is not None else {}
        )
        if action in ("click", "double_click", "right_click"):
            if not token:
                raise DriverError(f"{action} needs an element from the window's state.")
            return action, dict(token)
        if action == "type":
            return "type_text", {**here, **token, "text": text or ""}
        if action == "key":
            parts = _key_parts(keys or "")
            if not parts:
                raise DriverError("Say which key to press, e.g. ctrl+s or enter.")
            mods = [part for part in parts if part in _MODIFIERS]
            if len(parts) - len(mods) > 1:
                raise DriverError(
                    f"'{(keys or '')[:40]}' names more than one key. Press one key "
                    "or one shortcut at a time, and use type for text."
                )
            if mods and len(parts) > len(mods):
                return "hotkey", {**here, **token, "keys": parts}
            return "press_key", {**here, **token, "key": parts[-1]}
        if action == "scroll":
            return "scroll", {**here, **token, "direction": direction or "down"}
        if action == "focus":
            return "bring_to_front", dict(here)
        raise DriverError(f"Flow cannot {action} with Cua Driver.")


def _element_line(element: Element) -> str:
    line = f'[{element.index}] {element.role or "element"} "{element.name}"'
    if element.value:
        line += f" = {element.value}"
    if element.is_password:
        line += " [password]"
    if not element.enabled:
        line += " (disabled)"
    return line


def _screenshot(result: CallResult) -> bytes | None:
    for image in result.images:
        try:
            return base64.b64decode(image.data, validate=True)
        except (binascii.Error, ValueError):
            continue
    return None


__all__ = [
    "CALL_TIMEOUT_S",
    "EXE_NAME",
    "IDLE_S",
    "MAX_ELEMENTS",
    "WRAPPED_TOOLS",
    "CuaDesktop",
    "DriverError",
    "capability_manifest",
    "driver_environment",
    "find_driver",
]
