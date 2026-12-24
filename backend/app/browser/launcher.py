"""Find the user's Edge, and start it with a profile of Flow's own.

Flow never downloads a browser and never opens the user's own profile: Edge
is started with ``--user-data-dir`` in Flow's data folder, so it shares no
cookies, sign-ins, history or extensions with the user's browsing. Chromium's
one-instance rule is per profile folder, so this runs beside the user's Edge
as a browser of its own.

- **Finding it:** ``FLOW_BROWSER``, then Edge's App Paths entry in the
  registry (the user's, then the machine's), then the usual install folders.
  On Linux a Chromium build on PATH.
- **Starting it:** ``--remote-debugging-port=0`` lets the browser pick a free
  port and write it, with its endpoint's secret path, to
  ``DevToolsActivePort`` in the profile folder. Flow deletes any stale copy
  first and connects only to what the browser it started writes there.
- **Ending it:** the process goes in a Job Object (sandbox/job.py), so the
  browser and every process it starts end when Flow does, even if Flow
  crashes.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .errors import BrowserLaunchError, BrowserNotFoundError

if TYPE_CHECKING:
    from ..sandbox.job import CommandJob

logger = logging.getLogger(__name__)

#: The file Chromium writes its debugging port and endpoint path to.
PORT_FILE = "DevToolsActivePort"
#: How long a starting browser may take to write ``PORT_FILE``.
LAUNCH_TIMEOUT_S = 20.0
#: How long a browser asked to close may take before it is ended.
CLOSE_TIMEOUT_S = 5.0

_APP_PATHS = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe"
_LINUX_NAMES = (
    "microsoft-edge",
    "microsoft-edge-stable",
    "chromium",
    "chromium-browser",
    "google-chrome",
    "google-chrome-stable",
)

#: What every start of Flow's browser is given, besides the profile folder.
BROWSER_FLAGS: tuple[str, ...] = (
    "--remote-debugging-port=0",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-sync",
    "--disable-extensions",
    "--disable-component-extensions-with-background-pages",
    "--disable-default-apps",
    "--no-service-autorun",
    "--no-pings",
    "--hide-crash-restore-bubble",
    "--disable-session-crashed-bubble",
    # Each task has a window of its own, and most are behind another one. Edge
    # stops drawing and slows the timers of a page nobody sees, and then clicks
    # and screenshots wait for a frame that does not come.
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--disable-background-timer-throttling",
    "--disable-features=msEdgeSidebarV2,msUndersideButton,msShoppingTrigger",
    "--window-size=1280,900",
)


@dataclass(frozen=True)
class DevToolsEndpoint:
    """Where a started browser listens: its port and its endpoint's path."""

    port: int
    path: str

    @property
    def ws_url(self) -> str:
        return f"ws://127.0.0.1:{self.port}{self.path}"


def _registry_app_paths() -> list[str]:
    """Edge's App Paths entries, the user's first, in both registry views."""

    if sys.platform != "win32":
        return []
    import winreg

    found: list[str] = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(root, _APP_PATHS, 0, winreg.KEY_READ | view) as key:
                    value, _kind = winreg.QueryValueEx(key, "")
            except OSError:
                continue
            if isinstance(value, str) and value.strip():
                path = os.path.expandvars(value.strip().strip('"'))
                if path not in found:
                    found.append(path)
    return found


def _install_folders(environ: Mapping[str, str]) -> list[str]:
    paths: list[str] = []
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = environ.get(variable)
        if base:
            paths.append(
                str(Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe")
            )
    return paths


def find_browser(
    environ: Mapping[str, str] | None = None,
    *,
    registry: Callable[[], list[str]] = _registry_app_paths,
    is_file: Callable[[str], bool] = os.path.isfile,
    which: Callable[[str], str | None] = shutil.which,
    platform: str = sys.platform,
) -> Path:
    """The browser Flow starts. Raises BrowserNotFoundError when there is none.

    ``FLOW_BROWSER`` wins when it names a file; a ``FLOW_BROWSER`` that names
    nothing is an error rather than a quiet fall back to another browser.
    """

    env = os.environ if environ is None else environ
    override = (env.get("FLOW_BROWSER") or "").strip().strip('"')
    if override:
        if is_file(override):
            return Path(override)
        raise BrowserNotFoundError(
            f"FLOW_BROWSER is set to {override}, which is not a file."
        )
    if platform == "win32":
        candidates = [*registry(), *_install_folders(env)]
        for candidate in candidates:
            if candidate and is_file(candidate):
                return Path(candidate)
        raise BrowserNotFoundError(
            "Microsoft Edge was not found on this computer, so Flow's browser "
            "cannot start."
        )
    for name in _LINUX_NAMES:
        found = which(name)
        if found:
            return Path(found)
    raise BrowserNotFoundError(
        "No Chromium-based browser (Edge, Chromium or Chrome) was found on PATH."
    )


def default_profile_dir() -> Path:
    """``<data_dir>/browser/profile``: Flow's browser profile, never the user's."""

    from ..config import config

    return config.data_dir / "browser" / "profile"


def parse_port_file(text: str) -> DevToolsEndpoint:
    """The endpoint in a ``DevToolsActivePort`` file's text.

    Its first line is the port and its second the browser endpoint's path
    (``/devtools/browser/<id>``). Raises ValueError for anything else.
    """

    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) < 2:
        raise ValueError("DevToolsActivePort is incomplete.")
    try:
        port = int(lines[0])
    except ValueError:
        raise ValueError("DevToolsActivePort has no port.") from None
    if not 0 < port < 65536:
        raise ValueError("DevToolsActivePort has no valid port.")
    path = lines[1]
    if not path.startswith("/devtools/browser/") or any(c in path for c in " ?#\\"):
        raise ValueError("DevToolsActivePort has no browser endpoint.")
    return DevToolsEndpoint(port, path)


async def read_port_file(
    profile_dir: Path,
    *,
    timeout_s: float = LAUNCH_TIMEOUT_S,
    poll: float = 0.05,
    exited: Callable[[], int | None] = lambda: None,
) -> DevToolsEndpoint:
    """Wait for the browser to write ``DevToolsActivePort``, and read it.

    ``exited`` reports the browser's exit code once it has ended, so a browser
    that dies while starting is told apart from a slow one. Raises
    BrowserLaunchError on a timeout or an early exit.
    """

    target = profile_dir / PORT_FILE
    deadline = time.monotonic() + timeout_s
    problem = "it did not say where it listens"
    while True:
        try:
            return parse_port_file(target.read_text(encoding="utf-8"))
        except FileNotFoundError:
            # Not written yet: keep waiting.
            problem = "it did not say where it listens"
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            # Read while still being written: try again.
            problem = str(exc)
        code = exited()
        if code is not None:
            raise BrowserLaunchError(
                f"Flow's browser exited (code {code}) before it was ready. If "
                "another Flow is running, its browser may hold the profile."
            )
        if time.monotonic() >= deadline:
            raise BrowserLaunchError(
                f"Flow's browser did not get ready in {timeout_s:g} s: {problem}."
            )
        await asyncio.sleep(poll)


class LaunchedBrowser:
    """A browser Flow started: its process, its job and its endpoint."""

    def __init__(
        self,
        process: asyncio.subprocess.Process,
        endpoint: DevToolsEndpoint,
        profile_dir: Path,
        job: CommandJob | None = None,
    ) -> None:
        self.process = process
        self.endpoint = endpoint
        self.profile_dir = profile_dir
        self._job = job

    @property
    def pid(self) -> int:
        return self.process.pid

    @property
    def ws_url(self) -> str:
        return self.endpoint.ws_url

    def alive(self) -> bool:
        return self.process.returncode is None

    async def aclose(
        self,
        ask_to_close: Callable[[], Awaitable[object]] | None = None,
        *,
        timeout_s: float = CLOSE_TIMEOUT_S,
    ) -> None:
        """Close the browser: politely first (``ask_to_close``, which sends
        ``Browser.close``), then by ending its job or process tree."""

        if self.alive() and ask_to_close is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(ask_to_close(), timeout_s)
            with contextlib.suppress(TimeoutError, ProcessLookupError):
                await asyncio.wait_for(self.process.wait(), timeout_s)
        if self.alive():
            self._end_now()
            with contextlib.suppress(TimeoutError, ProcessLookupError):
                await asyncio.wait_for(self.process.wait(), timeout_s)
        self._close_job()

    def kill(self) -> None:
        """End the browser now, without asking it (Flow is shutting down)."""

        self._end_now()
        self._close_job()

    def _end_now(self) -> None:
        if self._job is not None and self._job.terminate():
            return
        if sys.platform != "win32":
            import signal

            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError):
            self.process.kill()

    def _close_job(self) -> None:
        job, self._job = self._job, None
        if job is not None:
            job.close()


async def launch(
    profile_dir: Path | None = None,
    *,
    command: Sequence[str] | None = None,
    timeout_s: float = LAUNCH_TIMEOUT_S,
    extra_args: Sequence[str] = (),
) -> LaunchedBrowser:
    """Start Flow's browser with its own profile and wait until it listens.

    ``command`` is the browser to run (default: ``find_browser()``); a test
    passes a stand-in. Raises BrowserNotFoundError or BrowserLaunchError.
    """

    from ..file_security import ensure_private_directory
    from ..sandbox.job import contain
    from ..sandbox.process import scrubbed_environment

    profile = (profile_dir or default_profile_dir()).resolve()
    ensure_private_directory(profile)
    # A copy left by a browser that did not exit cleanly would point at a port
    # someone else may now hold.
    with contextlib.suppress(FileNotFoundError):
        (profile / PORT_FILE).unlink()
    argv = [*(command or [str(find_browser())])]
    argv += [f"--user-data-dir={profile}", *BROWSER_FLAGS, *extra_args, "about:blank"]
    started = time.monotonic()
    try:
        if sys.platform == "win32":
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=scrubbed_environment(),
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
        else:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=scrubbed_environment(),
                start_new_session=True,
            )
    except OSError as exc:
        raise BrowserLaunchError(f"Flow's browser could not start: {exc}") from exc
    job = contain(process.pid)
    browser = LaunchedBrowser(process, DevToolsEndpoint(0, ""), profile, job)
    try:
        browser.endpoint = await read_port_file(
            profile, timeout_s=timeout_s, exited=lambda: process.returncode
        )
    except BaseException:
        await browser.aclose(timeout_s=2.0)
        raise
    logger.info(
        "Flow's browser started in %.0f ms (pid %s)",
        (time.monotonic() - started) * 1000,
        process.pid,
    )
    return browser


__all__ = [
    "BROWSER_FLAGS",
    "CLOSE_TIMEOUT_S",
    "LAUNCH_TIMEOUT_S",
    "PORT_FILE",
    "DevToolsEndpoint",
    "LaunchedBrowser",
    "default_profile_dir",
    "find_browser",
    "launch",
    "parse_port_file",
    "read_port_file",
]
