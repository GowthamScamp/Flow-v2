"""An MCP server Flow starts itself, spoken to over its stdin and stdout.

The server runs in a Job Object of its own (sandbox/job.py), so it ends with
Flow, and whatever it starts ends with it. Its environment has no credentials
but those its configuration names. Its stderr is kept, redacted and bounded,
for the server's status in Settings; it is never shown to the model.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import subprocess
import sys
from collections import deque
from collections.abc import AsyncIterator, Collection, Mapping, Sequence

from ..audit import hide_forms, redact_sensitive, secret_forms
from ..sandbox.job import CommandJob, contain
from ..sandbox.process import end_command, scrubbed_environment
from .protocol import MAX_MESSAGE_BYTES, McpClosed, McpError, Message, decode, encode

logger = logging.getLogger(__name__)

#: Lines of the server's stderr kept for its status.
STDERR_LINES = 200
#: How long a server Flow starts may take until it answers, in Settings and in a
#: task: the first run of one through ``npx`` or ``uvx`` downloads it.
START_TIMEOUT_S = 90.0

#: Characters cmd.exe reads as its own, not as part of an argument.
_CMD_SPECIAL = re.compile(r'[&|<>^()%!"\r\n]')


def batch_command_line(command: str, args: Sequence[str]) -> str | None:
    """The command line that gives a ``.cmd`` or ``.bat`` its arguments whole.

    ``npx`` and most other launchers are batch files on Windows, and cmd.exe
    reads their arguments again: ``https://host/?a=1&b=2`` ended at the ``&``
    and what followed ran as a command of its own. None when no argument needs
    this, or for a program that is not a batch file.
    """

    if not command.lower().endswith((".cmd", ".bat")):
        return None
    if not any(_CMD_SPECIAL.search(arg) for arg in args):
        return None
    line = f'"{command}"'
    for arg in args:
        if "\r" in arg or "\n" in arg:
            raise McpError("An argument of a .cmd server cannot hold a line break.")
        # Backslashes before a quote are doubled, so the quote still ends the
        # argument; "%%cd:~,%" stands for a "%" that names no variable.
        quoted = re.sub(r'(\\*)"', r'\1\1""', arg)
        quoted = re.sub(r"(\\+)$", r"\1\1", quoted)
        line += ' "' + quoted.replace("%", "%%cd:~,%") + '"'
    return line


class StdioTransport:
    """One server process: newline-delimited JSON-RPC on its pipes."""

    def __init__(
        self,
        command: str,
        args: Sequence[str] = (),
        *,
        env: Mapping[str, str] | None = None,
        cwd: str | None = None,
        name: str = "server",
        secrets: Collection[str] = (),
    ) -> None:
        self._command = command
        self._args = tuple(args)
        self._env = dict(env or {})
        #: The values among ``env`` that no message may show.
        self._secrets = secret_forms(secrets)
        self._cwd = cwd
        self._name = name
        self._process: asyncio.subprocess.Process | None = None
        self._job: CommandJob | None = None
        self._stderr: deque[str] = deque(maxlen=STDERR_LINES)
        self._stderr_task: asyncio.Task[None] | None = None
        self._write_lock = asyncio.Lock()

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    @property
    def alive(self) -> bool:
        return self._process is not None and self._process.returncode is None

    def stderr_tail(self, lines: int = 20) -> list[str]:
        """The server's last lines of stderr, secrets removed."""

        return list(self._stderr)[-lines:]

    async def last_words(self, lines: int = 3) -> list[str]:
        """``stderr_tail`` of a server that is ending: what it says of why can
        still be on its way when its stdout has closed."""

        if self._stderr_task is not None:
            await asyncio.wait({self._stderr_task}, timeout=1)
        return self.stderr_tail(lines)

    async def start(self) -> None:
        if self._process is not None:
            return
        flags = (
            getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        )
        env = {**scrubbed_environment(), **self._env}
        batch = (
            batch_command_line(self._command, self._args)
            if sys.platform == "win32"
            else None
        )
        try:
            if batch is not None:
                self._process = await asyncio.create_subprocess_shell(
                    batch,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                    cwd=self._cwd,
                    limit=MAX_MESSAGE_BYTES,
                    creationflags=flags,
                )
            else:
                self._process = await asyncio.create_subprocess_exec(
                    self._command,
                    *self._args,
                    stdin=asyncio.subprocess.PIPE,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env,
                    cwd=self._cwd,
                    limit=MAX_MESSAGE_BYTES,
                    creationflags=flags,
                )
        except OSError as exc:
            raise McpError(f"{self._name} could not be started: {exc}") from exc
        self._job = contain(self._process.pid)
        self._stderr_task = asyncio.create_task(self._drain_stderr())

    async def send(self, message: Message, *, timeout_s: float | None = None) -> None:
        """Write one message. A server that does not read its stdin holds the
        write up: ``timeout_s`` ends the wait with ``TimeoutError``."""

        process = self._process
        if process is None or process.stdin is None or process.returncode is not None:
            raise McpClosed(f"{self._name} is not running.")
        async with asyncio.timeout(timeout_s), self._write_lock:
            try:
                process.stdin.write(encode(message))
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError) as exc:
                raise McpClosed(f"{self._name} stopped reading.") from exc

    async def messages(self) -> AsyncIterator[Message]:
        """Every message the server writes, until its stdout closes."""

        process = self._process
        if process is None or process.stdout is None:
            return
        while True:
            try:
                line = await process.stdout.readline()
            except (ValueError, asyncio.LimitOverrunError):
                raise McpError(f"{self._name} sent a line longer than 16 MB.") from None
            if not line:
                return
            if not line.strip():
                continue
            try:
                decoded = decode(line)
            except McpError:
                # A server that logs to stdout breaks the protocol; its line
                # is kept with the stderr rather than ending the connection.
                self._keep_stderr(line.decode("utf-8", errors="replace"))
                continue
            for message in decoded:
                yield message

    async def close(self) -> None:
        process, self._process = self._process, None
        job, self._job = self._job, None
        if process is not None:
            if process.stdin is not None:
                with contextlib.suppress(OSError, RuntimeError):
                    process.stdin.close()
            with contextlib.suppress(TimeoutError, ProcessLookupError):
                await asyncio.wait_for(process.wait(), timeout=2)
            await end_command(process, job)
        elif job is not None:
            job.close()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stderr_task
            self._stderr_task = None

    def kill(self) -> None:
        """End the server now, from a stop hook: no waiting."""

        process = self._process
        if self._job is not None:
            self._job.terminate()
        if process is not None and process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()

    async def _drain_stderr(self) -> None:
        process = self._process
        if process is None or process.stderr is None:
            return
        stream = process.stderr
        with contextlib.suppress(ValueError, asyncio.LimitOverrunError):
            while line := await stream.readline():
                self._keep_stderr(line.decode("utf-8", errors="replace"))

    def _keep_stderr(self, text: str) -> None:
        # The known ones first: of one with spaces in it, the general rule takes the
        # first word and leaves the others to be read.
        text = hide_forms(text.rstrip(), self._secrets)
        cleaned = str(redact_sensitive(text, limit=500))
        if cleaned:
            self._stderr.append(cleaned)


__all__ = ["START_TIMEOUT_S", "STDERR_LINES", "StdioTransport", "batch_command_line"]
