"""Trusted local subprocess runner.

This is not an isolation boundary. Production selection can construct it with
host execution disabled until the workspace is trusted; direct construction is
kept enabled for explicit development/test use.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncIterator
from pathlib import Path

from .base import DEFAULT_TIMEOUT_S, BoundedText, ExecResult, OutputChunk, Sandbox
from .process import (
    scrubbed_environment,
    stream_process,
    subprocess_group_options,
    terminate_process_tree,
)
from .pty_process import PtyProcess, pty_available, strip_terminal_codes

_MAX_OUTPUT_CHARS = 40_000


class LocalSandbox(Sandbox):
    name = "local"
    network_isolated = False

    def __init__(
        self,
        workspace_dir: str | os.PathLike[str],
        *,
        allow_host_execution: bool = True,
        use_pty: bool = False,
    ) -> None:
        self._workspace = Path(workspace_dir).resolve()
        self._workspace.mkdir(parents=True, exist_ok=True)
        self._allow_host_execution = allow_host_execution
        # A pseudo-terminal makes programs flush line by line, so output streams
        # while the command runs rather than all at once when it exits.
        self._use_pty = use_pty and pty_available()
        self._last_proc: asyncio.subprocess.Process | None = None
        self._last_timed_out = False
        self._last_exit_code: int | None = None

    @property
    def can_execute(self) -> bool:
        return self._allow_host_execution

    async def stream(
        self,
        command: str,
        *,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        network: bool = False,
    ) -> AsyncIterator[OutputChunk]:
        del network  # local egress cannot be technically isolated
        self._last_timed_out = False
        self._last_exit_code = None
        if not self._allow_host_execution:
            self._last_proc = None
            self._last_exit_code = 126
            yield OutputChunk(
                stream="stderr",
                text=(
                    "Host execution is disabled for this workspace. Mark the workspace "
                    "trusted or enable Docker isolation before running commands.\n"
                ),
            )
            return

        if self._use_pty:
            async for chunk in self._stream_pty(command, timeout_s):
                yield chunk
            return

        proc = await asyncio.create_subprocess_exec(
            *_shell_argv(command),
            cwd=str(self._workspace),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=scrubbed_environment(),
            **subprocess_group_options(),
        )
        self._last_proc = proc
        try:
            async for chunk in stream_process(proc, timeout_s):
                if chunk.stream == "_timeout":
                    self._last_timed_out = True
                yield chunk
        finally:
            if proc.returncode is None:
                await terminate_process_tree(proc)
            self._last_exit_code = proc.returncode

    async def _stream_pty(
        self, command: str, timeout_s: int
    ) -> AsyncIterator[OutputChunk]:
        """Run on a pseudo-terminal: one merged stream, control codes removed."""

        env = {
            **scrubbed_environment(),
            # Plain output for a reader that is not a terminal emulator.
            "NO_COLOR": "1",
            "TERM": "dumb",
            "PYTHONUNBUFFERED": "1",
        }
        session = PtyProcess.spawn(_shell_argv(command), cwd=self._workspace, env=env)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.001, float(timeout_s))
        try:
            while True:
                remaining = deadline - loop.time()
                if remaining <= 0:
                    self._last_timed_out = True
                    yield OutputChunk(stream="_timeout", text="")
                    return
                try:
                    chunk = await asyncio.wait_for(session.read(), timeout=remaining)
                except TimeoutError:
                    self._last_timed_out = True
                    yield OutputChunk(stream="_timeout", text="")
                    return
                if chunk is None:
                    break
                text = strip_terminal_codes(chunk)
                if text:
                    yield OutputChunk(stream="stdout", text=text)
        finally:
            # Always: it ends a process still running and releases the terminal's
            # handles either way.
            await session.terminate()
            self._last_exit_code = session.exit_code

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


def _shell_argv(command: str) -> list[str]:
    if sys.platform == "win32":
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    return ["bash", "-c", command]


def _cap(text: str) -> str:
    if len(text) <= _MAX_OUTPUT_CHARS:
        return text
    return (
        text[:_MAX_OUTPUT_CHARS]
        + f"\n[output truncated — {len(text) - _MAX_OUTPUT_CHARS} more chars]"
    )
