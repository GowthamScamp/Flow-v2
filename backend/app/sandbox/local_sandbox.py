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

_MAX_OUTPUT_CHARS = 40_000


class LocalSandbox(Sandbox):
    name = "local"
    network_isolated = False

    def __init__(
        self,
        workspace_dir: str | os.PathLike[str],
        *,
        allow_host_execution: bool = True,
    ) -> None:
        self._workspace = Path(workspace_dir).resolve()
        self._workspace.mkdir(parents=True, exist_ok=True)
        self._allow_host_execution = allow_host_execution
        self._last_proc: asyncio.subprocess.Process | None = None
        self._last_timed_out = False
        self._last_exit_code: int | None = None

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
