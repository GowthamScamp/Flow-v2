"""Trusted local subprocess runner.

This is not an isolation boundary. Production selection can construct it with
host execution disabled until the workspace is trusted; direct construction is
kept enabled for explicit development/test use.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path

from .base import DEFAULT_TIMEOUT_S, BoundedText, ExecResult, OutputChunk, Sandbox
from .job import contain
from .process import (
    command_environment,
    end_command,
    stream_process,
    subprocess_group_options,
)
from .pty_process import PtyProcess, TerminalText, pty_available
from .shell import host_platform, host_shell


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
        self._shell = host_shell()
        self.shell = self._shell.kind
        self.platform = host_platform()
        # A pseudo-terminal makes programs flush line by line, so output streams
        # while the command runs rather than all at once when it exits. Only bash
        # can close a terminal's input for the command (Shell.argv); under
        # PowerShell a program asking a question would wait out its timeout.
        self._use_pty = use_pty and pty_available() and self.shell == "bash"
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
            *self._shell.argv(command),
            cwd=str(self._workspace),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=command_environment(),
            **subprocess_group_options(),
        )
        self._last_proc = proc
        job = contain(proc.pid)
        try:
            # Closed before end_command, which reads the same pipes: if whoever is
            # reading this stops early, its readers would otherwise still be running.
            async with aclosing(stream_process(proc, timeout_s)) as chunks:
                async for chunk in chunks:
                    if chunk.stream == "_timeout":
                        self._last_timed_out = True
                    yield chunk
        finally:
            await end_command(proc, job)
            self._last_exit_code = proc.returncode

    async def _stream_pty(
        self, command: str, timeout_s: int
    ) -> AsyncIterator[OutputChunk]:
        """Run on a pseudo-terminal: one merged stream, control codes removed."""

        session = PtyProcess.spawn(
            self._shell.argv(command),
            cwd=self._workspace,
            env=command_environment(),
        )
        job = contain(session.pid)
        plain = TerminalText()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(0.001, float(timeout_s))
        try:
            while True:
                remaining = deadline - loop.time()
                timed_out = remaining <= 0
                if not timed_out:
                    try:
                        chunk = await asyncio.wait_for(
                            session.read(), timeout=remaining
                        )
                    except TimeoutError:
                        timed_out = True
                if (timed_out or chunk is None) and (text := plain.rest()):
                    yield OutputChunk(stream="stdout", text=text)
                if timed_out:
                    self._last_timed_out = True
                    yield OutputChunk(stream="_timeout", text="")
                    return
                if chunk is None:
                    break
                text = plain.feed(chunk)
                if text:
                    yield OutputChunk(stream="stdout", text=text)
        finally:
            # Always: it ends a process still running and releases the terminal's
            # handles either way. Stopping the job first is immediate, and closing
            # it ends whatever the command left running.
            if job is not None and session.alive():
                job.terminate()
            await session.terminate()
            self._last_exit_code = session.exit_code
            if job is not None:
                job.close()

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
