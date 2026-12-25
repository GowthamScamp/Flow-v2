"""Ephemeral Docker execution with network and resource isolation."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path

from .base import DEFAULT_TIMEOUT_S, BoundedText, ExecResult, OutputChunk, Sandbox
from .process import scrubbed_environment, stream_process, terminate_process_tree

DEFAULT_IMAGE = "python:3.12-slim"
RUNTIME_IMAGES = {
    "node": "node:22-bookworm-slim",
    "go": "golang:1.24-bookworm",
    "rust": "rust:1.88-bookworm",
    "python": DEFAULT_IMAGE,
}
_PROBE_TTL_S = 60.0
#: For a workspace that needs Docker, "not running" is believed only this long.
_DOWN_FOR_S = 5.0
_probe_cache: tuple[float, bool] | None = None
#: Held by the one refresh in the background.
_refreshing = threading.Lock()


def _probe_docker() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        result = subprocess.run(
            ["docker", "info"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            env=scrubbed_environment(),
        )
        return result.returncode == 0
    except Exception:
        return False


def docker_available() -> bool:
    global _probe_cache
    now = time.monotonic()
    if _probe_cache is not None and now - _probe_cache[0] < _PROBE_TTL_S:
        return _probe_cache[1]
    result = _probe_docker()
    _probe_cache = (now, result)
    return result


def docker_last_known() -> bool:
    """What Docker last answered, at once; an old answer is asked for again behind
    it. Nothing that decides where a command runs may rest on this."""

    cached = _probe_cache
    stale = cached is None or time.monotonic() - cached[0] >= _PROBE_TTL_S
    if stale and _refreshing.acquire(blocking=False):

        def refresh() -> None:
            try:
                docker_available()
            finally:
                _refreshing.release()

        try:
            threading.Thread(
                target=refresh, name="flow-docker-probe", daemon=True
            ).start()
        except RuntimeError:
            # No thread to be had: the next one asks.
            _refreshing.release()
    return cached is not None and cached[1]


def look_again_if_down() -> None:
    """Ask Docker again if it was not running a moment ago.

    The message about that asks the user to start it, and doing so did not help
    for another minute.
    """

    global _probe_cache
    if (
        _probe_cache is not None
        and not _probe_cache[1]
        and time.monotonic() - _probe_cache[0] >= _DOWN_FOR_S
    ):
        _probe_cache = None


def project_runtime_image(workspace_dir: str | os.PathLike[str]) -> str:
    workspace = Path(workspace_dir)
    if (workspace / "package.json").is_file():
        return RUNTIME_IMAGES["node"]
    if (workspace / "go.mod").is_file():
        return RUNTIME_IMAGES["go"]
    if (workspace / "Cargo.toml").is_file():
        return RUNTIME_IMAGES["rust"]
    return RUNTIME_IMAGES["python"]


def docker_image_available(image: str) -> bool:
    if not docker_available():
        return False
    try:
        result = subprocess.run(
            ["docker", "image", "inspect", image],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            env=scrubbed_environment(),
        )
        return result.returncode == 0
    except Exception:
        return False


class DockerSandbox(Sandbox):
    name = "docker"
    network_isolated = True

    def __init__(
        self,
        workspace_dir: str | os.PathLike[str],
        *,
        image: str = DEFAULT_IMAGE,
    ) -> None:
        self._workspace = Path(workspace_dir).resolve()
        self._workspace.mkdir(parents=True, exist_ok=True)
        self._image = image
        self._last_proc: asyncio.subprocess.Process | None = None
        self._last_timed_out = False
        self._last_exit_code: int | None = None

    def _docker_argv(self, command: str, *, network: bool, name: str) -> list[str]:
        return [
            "docker",
            "run",
            "--rm",
            "-i",
            "--name",
            name,
            "--network",
            "bridge" if network else "none",
            "--user",
            "1000:1000",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,size=64m",
            "-v",
            f"{self._workspace}:/workspace:rw",
            "-w",
            "/workspace",
            "--memory",
            "512m",
            "--cpus",
            "1.0",
            "--pids-limit",
            "256",
            self._image,
            "sh",
            "-lc",
            command,
        ]

    async def stream(
        self,
        command: str,
        *,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        network: bool = False,
    ) -> AsyncIterator[OutputChunk]:
        name = f"flow-{uuid.uuid4().hex[:16]}"
        proc = await asyncio.create_subprocess_exec(
            *self._docker_argv(command, network=network, name=name),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=scrubbed_environment(),
        )
        self._last_proc = proc
        self._last_timed_out = False
        try:
            # Closed here, as LocalSandbox does: stopped early, its readers would
            # otherwise go on reading a process that is being ended.
            async with aclosing(stream_process(proc, timeout_s)) as chunks:
                async for chunk in chunks:
                    if chunk.stream == "_timeout":
                        self._last_timed_out = True
                    yield chunk
        finally:
            if proc.returncode is None:
                # Killing the Docker CLI alone can leave a detached daemon-side
                # container. Its unique name gives cancellation a cleanup target.
                await _kill_container(name)
                await terminate_process_tree(proc)
            self._last_exit_code = proc.returncode

    async def run(
        self,
        command: str,
        *,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        network: bool = False,
    ) -> ExecResult:
        stdout = BoundedText()
        stderr = BoundedText()
        async for chunk in self.stream(command, timeout_s=timeout_s, network=network):
            if chunk.stream == "stdout":
                stdout.append(chunk.text)
            elif chunk.stream == "stderr":
                stderr.append(chunk.text)
        return ExecResult(
            exit_code=None if self._last_timed_out else self._last_exit_code,
            stdout=stdout.value(),
            stderr=stderr.value(),
            timed_out=self._last_timed_out,
        )

    def result_from_stream(self, stdout: str, stderr: str) -> ExecResult:
        return ExecResult(
            exit_code=None if self._last_timed_out else self._last_exit_code,
            stdout=stdout,
            stderr=stderr,
            timed_out=self._last_timed_out,
        )


async def _kill_container(name: str) -> None:
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "kill",
            name,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            env=scrubbed_environment(),
        )
        await asyncio.wait_for(proc.wait(), timeout=8)
    except (OSError, TimeoutError):
        logging.getLogger(__name__).warning(
            "Handled failure in _kill_container", exc_info=True
        )
