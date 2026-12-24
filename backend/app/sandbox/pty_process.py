"""Processes on a real pseudo-terminal: ConPTY on Windows, ``pty`` elsewhere.

A program attached to a terminal behaves the way it does for a person: it
flushes line by line instead of buffering until exit, shows progress, and asks
interactive questions. Commands the agent runs use one so their output streams
promptly (with terminal control sequences stripped for the model); the
workbench terminal panel uses one to give the user their own shell.

Reads and waits run on worker threads, never on the event loop.
"""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_READ_SIZE = 8_192

# CSI (ESC [ … final), OSC (ESC ] … BEL or ST), and two-byte escapes.
_ANSI = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]"
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|\x1b[@-Z\\-_]"
)


def strip_terminal_codes(text: str) -> str:
    """Plain text from terminal output: no colours, cursor moves or titles."""

    cleaned = _ANSI.sub("", text).replace("\r\n", "\n")
    # A bare carriage return redraws the line (progress bars); keep the last draw.
    return "\n".join(line.rsplit("\r", 1)[-1] for line in cleaned.split("\n"))


#: The start of a control sequence whose end has not arrived yet.
_UNFINISHED = re.compile(r"\x1b(?:\[[0-?]*[ -/]*|\][^\x07\x1b]*\x1b?)?\Z")
#: More than this waiting for its end is not a control sequence.
_MOST_HELD_BACK = 4_096


class TerminalText:
    """``strip_terminal_codes`` for output that arrives in pieces.

    A piece can end between ``\\r`` and ``\\n``, or inside a colour code. Read on
    its own, the first lost the whole line (a line's last redraw was then the
    nothing after ``\\r``) and the second left ``[31m`` in the text. So the end of
    a piece waits for the next one when it is not known yet what it is.
    """

    def __init__(self) -> None:
        self._held = ""

    def feed(self, piece: str) -> str:
        text = self._held + piece
        self._held = ""
        unfinished = _UNFINISHED.search(text)
        if unfinished is not None and len(text) - unfinished.start() <= _MOST_HELD_BACK:
            self._held, text = text[unfinished.start() :], text[: unfinished.start()]
        if text.endswith("\r"):
            # The line so far may still be redrawn, or may just be ending.
            start = text.rfind("\n") + 1
            if len(text) - start <= _MOST_HELD_BACK:
                self._held, text = text[start:] + self._held, text[:start]
        return strip_terminal_codes(text)

    def rest(self) -> str:
        """What was still waiting when the output ended."""

        text, self._held = self._held, ""
        return strip_terminal_codes(text.removesuffix("\r"))


def pty_available() -> bool:
    if sys.platform == "win32":
        try:
            import winpty  # noqa: F401
        except ImportError:
            return False
        return True
    return True


def user_shell() -> list[str]:
    """The shell a person would get in a terminal on this machine."""

    if sys.platform == "win32":
        return ["powershell.exe", "-NoLogo"]
    return [os.environ.get("SHELL") or "/bin/bash", "-i"]


class PtyProcess:
    """One process on a pseudo-terminal."""

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.exit_code: int | None = None

    @classmethod
    def spawn(
        cls,
        argv: list[str],
        *,
        cwd: str | os.PathLike[str],
        env: dict[str, str],
        cols: int = 120,
        rows: int = 30,
    ) -> PtyProcess:
        if sys.platform == "win32":
            return _WindowsPty(argv, cwd=cwd, env=env, cols=cols, rows=rows)
        else:
            return _PosixPty(argv, cwd=cwd, env=env, cols=cols, rows=rows)

    async def read(self) -> str | None:
        """The next output, or None once the terminal has closed."""
        raise NotImplementedError

    def write(self, data: str) -> None:
        raise NotImplementedError

    def resize(self, cols: int, rows: int) -> None:
        raise NotImplementedError

    def alive(self) -> bool:
        raise NotImplementedError

    async def terminate(self) -> None:
        """End the process and everything it started."""
        raise NotImplementedError


async def _kill_tree_windows(pid: int) -> None:
    with contextlib.suppress(OSError, subprocess.SubprocessError, TimeoutError):
        killer = await asyncio.create_subprocess_exec(
            "taskkill.exe",
            "/PID",
            str(pid),
            "/T",
            "/F",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        await asyncio.wait_for(killer.wait(), timeout=5)


if sys.platform == "win32":

    class _WindowsPty(PtyProcess):
        def __init__(
            self,
            argv: list[str],
            *,
            cwd: str | os.PathLike[str],
            env: dict[str, str],
            cols: int,
            rows: int,
        ) -> None:
            from winpty import PtyProcess as WinPty

            self._proc = WinPty.spawn(
                argv, cwd=str(Path(cwd)), env=env, dimensions=(rows, cols)
            )
            super().__init__(int(self._proc.pid))

        def _read_blocking(self) -> str | None:
            while True:
                try:
                    chunk: str = self._proc.read(_READ_SIZE)
                except EOFError:
                    return None
                if chunk:
                    return chunk
                if not self._proc.isalive():
                    return None
                # winpty returns "" while nothing is pending; wait briefly.
                time.sleep(0.02)

        async def read(self) -> str | None:
            chunk = await asyncio.to_thread(self._read_blocking)
            if chunk is None:
                self.exit_code = self._proc.exitstatus
            return chunk

        def write(self, data: str) -> None:
            self._proc.write(data)

        def resize(self, cols: int, rows: int) -> None:
            self._proc.setwinsize(rows, cols)

        def alive(self) -> bool:
            return bool(self._proc.isalive())

        async def terminate(self) -> None:
            if self._proc.isalive():
                await _kill_tree_windows(self.pid)
                with contextlib.suppress(Exception):
                    self._proc.terminate(force=True)
            self.exit_code = self._proc.exitstatus
            with contextlib.suppress(Exception):
                self._proc.close(force=True)
            # pywinpty's isalive() marks the process closed once it exits, which
            # turns close() into a no-op and leaves its two loopback sockets
            # open. Close them here so a finished command releases everything.
            for name in ("fileobj", "_server"):
                closer = getattr(getattr(self._proc, name, None), "close", None)
                if callable(closer):
                    with contextlib.suppress(OSError):
                        closer()

else:
    import fcntl
    import pty
    import signal
    import struct
    import termios

    class _PosixPty(PtyProcess):
        def __init__(
            self,
            argv: list[str],
            *,
            cwd: str | os.PathLike[str],
            env: dict[str, str],
            cols: int,
            rows: int,
        ) -> None:
            master, slave = pty.openpty()
            self._master = master
            self.resize_fd(slave, cols, rows)
            self._proc = subprocess.Popen(
                argv,
                stdin=slave,
                stdout=slave,
                stderr=slave,
                cwd=str(cwd),
                env=env,
                start_new_session=True,
                close_fds=True,
            )
            os.close(slave)
            self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
            super().__init__(self._proc.pid)

        @staticmethod
        def resize_fd(fd: int, cols: int, rows: int) -> None:
            fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

        def _read_blocking(self) -> str | None:
            # A read may end in the middle of a character: wait for the rest of it.
            while True:
                try:
                    data = os.read(self._master, _READ_SIZE)
                except OSError:
                    return None
                if not data:
                    return None
                if text := self._decoder.decode(data):
                    return text

        async def read(self) -> str | None:
            chunk = await asyncio.to_thread(self._read_blocking)
            if chunk is None:
                self.exit_code = await asyncio.to_thread(self._proc.wait)
            return chunk

        def write(self, data: str) -> None:
            os.write(self._master, data.encode("utf-8"))

        def resize(self, cols: int, rows: int) -> None:
            self.resize_fd(self._master, cols, rows)

        def alive(self) -> bool:
            return self._proc.poll() is None

        async def terminate(self) -> None:
            # The group too when the process itself has gone: what it left running
            # ends with it, as a Windows job does.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._proc.pid, signal.SIGKILL)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.exit_code = await asyncio.to_thread(self._proc.wait, 5)
            with contextlib.suppress(OSError):
                os.close(self._master)
