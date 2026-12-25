"""Shared subprocess hardening for local and Docker execution."""

from __future__ import annotations

import asyncio
import codecs
import contextlib
import os
import re
import signal
import subprocess
import sys
from collections.abc import AsyncGenerator
from typing import TypedDict
from urllib.parse import urlsplit

from .base import OutputChunk
from .job import CommandJob

#: Once a command has exited, the wait for the rest of its output ends after this
#: long with nothing arriving, or this long in all. What it started in the background
#: may hold the pipes open for good, and the tool used to wait out its timeout.
_QUIET_AFTER_EXIT_S = 1.0
_MOST_AFTER_EXIT_S = 10.0
#: How often a command is checked for having exited while it prints nothing.
#: A ``proc.wait()`` begun before it exits cannot say: it only returns once the
#: pipes have closed.
_EXIT_POLL_S = 0.1
_PIPES_CLOSE_S = 2.0

# A bare `key` term is included because `api_key`/`access_key` alone let
# SSH_KEY, DEPLOY_KEY, OPENAI_KEY and LICENSE_KEY through. `pat` catches the
# GH_PAT spelling of a personal access token; PATH and PATHEXT are unaffected
# because the term must end at `_` or end-of-name.
#
# Two tempting terms are deliberately absent. `session` would strip
# DBUS_SESSION_BUS_ADDRESS and XDG_SESSION_*, which are ordinary desktop
# variables a subprocess may legitimately need -- SESSION_KEY and SESSION_TOKEN
# are already covered by `key` and `token`. `pwd` would strip PWD, the POSIX
# working directory, while `passwd` already covers the credential spelling.
#
# The last line names what the pattern cannot reach: PGPASSWORD and SSHPASS have no
# separator, MYSQL_PWD is the `pwd` spelling, and a JWT is a credential itself.
_SECRET_NAME = re.compile(
    r"(?:^|_)(?:key|api_?key|access_?key|private_?key|(?:auth)?token|pat|secret"
    r"|password|passwd|passphrase|credential|auth|cookie)s?(?:_|$)"
    r"|^(?:database_url|redis_url|mongodb_uri|dsn)$|(?:^|_)connection_string$"
    r"|^(?:pgpassword|sshpass|mysql_pwd|jwt)$|_jwt$",
    re.IGNORECASE,
)
#: A password written into an address: ``postgres://user:password@host/db``.
#: The scheme is bounded and the name holds no colon, so a long value stays quick.
_URL_PASSWORD = re.compile(
    r"\b[a-z][a-z0-9+.-]{0,30}://[^\s/?#@:]*:[^\s/?#@]+@", re.IGNORECASE
)


#: What desktop/electron/main.cjs sets for this backend, its token apart. The
#: folder is the user's real data, under a name other programs read too.
_SET_BY_THE_DESKTOP_APP = (
    "DATA_DIR",
    "FRONTEND_DIR",
    "FLOW_DESKTOP_LOG_PATH",
    "FLOW_INSTALLED",
)


def _credentialed_proxy(name: str, value: str) -> bool:
    """Return whether a proxy variable embeds credentials in URL userinfo.

    Proxy settings are useful for approved network operations, so benign proxy
    URLs stay available. Credentials embedded before ``@`` are different: any
    agent-launched command could print or exfiltrate them. Scheme-less proxy
    values are normalized only for parsing; the original value is never logged
    or rewritten.
    """

    normalized_name = name.strip().upper()
    if normalized_name == "NO_PROXY" or not (
        normalized_name == "PROXY" or normalized_name.endswith("_PROXY")
    ):
        return False
    candidate = value.strip()
    if not candidate:
        return False
    parse_target = candidate if "://" in candidate else f"//{candidate}"
    try:
        parsed = urlsplit(parse_target)
    except ValueError:
        # An invalid proxy URL is not useful to a subprocess. If its authority
        # visibly carries userinfo, fail closed without exposing the value.
        authority = parse_target.removeprefix("//").split("/", 1)[0]
        return "@" in authority
    return (
        parsed.username is not None
        or parsed.password is not None
        or "@" in parsed.netloc
    )


def scrubbed_environment(source: dict[str, str] | None = None) -> dict[str, str]:
    """Return a subprocess environment without credentials.

    Shell tools need PATH, locale, temp and runtime variables, so an allowlist is
    too brittle. Secret-shaped names are removed recursively at the process
    boundary instead. Provider adapters retain their credentials in this process.

    Nor does it hold what the desktop app sets for Flow alone. With its
    ``DATA_DIR`` a git hook, a server or a command typed in the Shell panel worked
    on the user's real data, and so did Flow's own tests run in Flow. The app
    names its log file whether it is installed or started from source; a backend
    started by hand has none, and what the developer set then stays.
    """
    env = dict(os.environ if source is None else source)
    if env.get("FLOW_INSTALLED") or env.get("FLOW_DESKTOP_LOG_PATH"):
        for name in _SET_BY_THE_DESKTOP_APP:
            env.pop(name, None)
    return {
        key: value
        for key, value in env.items()
        if not _SECRET_NAME.search(key)
        and not _URL_PASSWORD.search(value)
        and not _credentialed_proxy(key, value)
    }


def command_environment() -> dict[str, str]:
    """The environment for a command the agent runs: nothing to wait on or to read.

    No credentials. ``CI`` keeps test runners out of watch mode, which Vitest and
    Create React App enter on a terminal and then wait in until the timeout. The
    pager and credential prompts would wait the same way. ``PYTHONIOENCODING``
    stops Python writing cp1252 on a Windows pipe, where a test printing a check
    mark raises for a reason that has nothing to do with what is being tested.
    """

    env = scrubbed_environment()
    env.pop("FORCE_COLOR", None)
    return {
        **env,
        "CI": "1",
        "GIT_PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
        "NO_COLOR": "1",
        "PAGER": "cat",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "TERM": "dumb",
    }


class ProcessGroupOptions(TypedDict, total=False):
    creationflags: int
    start_new_session: bool


def subprocess_group_options() -> ProcessGroupOptions:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


async def terminate_process_tree(proc: asyncio.subprocess.Process) -> None:
    """Best-effort termination of a process and all descendants."""
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        try:
            killer = await asyncio.create_subprocess_exec(
                "taskkill.exe",
                "/PID",
                str(proc.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                env=scrubbed_environment(),
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            await asyncio.wait_for(killer.wait(), timeout=5)
        except Exception:
            proc.kill()
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            proc.kill()
    with contextlib.suppress(TimeoutError, ProcessLookupError):
        await asyncio.wait_for(proc.wait(), timeout=5)


async def end_command(proc: asyncio.subprocess.Process, job: CommandJob | None) -> None:
    """End what is left of a command: itself, and whatever it left running.

    A command's processes end with it. A server it put in the background would
    otherwise run on with no one able to reach or stop it.
    """

    if proc.returncode is None:
        if job is not None and job.terminate():
            with contextlib.suppress(TimeoutError, ProcessLookupError):
                await asyncio.wait_for(proc.wait(), timeout=5)
        await terminate_process_tree(proc)
    if job is not None:
        job.close()
    elif sys.platform != "win32":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
    await _until_pipes_close(proc)


async def _until_pipes_close(proc: asyncio.subprocess.Process) -> None:
    """Release a finished command's pipes here, not whenever the loop next gets to it.

    With nothing left holding them they close now, and reading to the end is what
    shows it: ``proc.wait()`` returns at once for a process that has already exited,
    whatever its pipes are doing. What is left to read has already been given up on.
    """

    async def read_to_end(reader: asyncio.StreamReader) -> None:
        while await reader.read(8192):
            pass

    readers = [reader for reader in (proc.stdout, proc.stderr) if reader is not None]
    with contextlib.suppress(TimeoutError, ProcessLookupError):
        async with asyncio.timeout(_PIPES_CLOSE_S):
            await asyncio.gather(*(read_to_end(reader) for reader in readers))
            await proc.wait()


async def stream_process(
    proc: asyncio.subprocess.Process,
    timeout_s: int | float,
) -> AsyncGenerator[OutputChunk, None]:
    """Interleave output using a true wall-clock deadline.

    The former implementation applied ``timeout_s`` to every individual read,
    so a process printing one line per second could run forever. This deadline is
    computed once and therefore includes the full lifetime regardless of output.
    """
    # Back-pressure noisy children instead of allowing decoded output to grow
    # without bound while a WebSocket/database consumer is slow.
    queue: asyncio.Queue[OutputChunk | object] = asyncio.Queue(maxsize=32)
    done = object()

    async def drain(reader: asyncio.StreamReader, label: str) -> None:
        # Kept between reads: one may end in the middle of a character, and each
        # half on its own is unreadable.
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            while True:
                chunk = await reader.read(8192)
                text = decoder.decode(chunk, final=not chunk)
                if text:
                    await queue.put(OutputChunk(stream=label, text=text))
                if not chunk:
                    return
        finally:
            await queue.put(done)

    assert proc.stdout is not None and proc.stderr is not None
    tasks = [
        asyncio.create_task(drain(proc.stdout, "stdout")),
        asyncio.create_task(drain(proc.stderr, "stderr")),
    ]
    finished = 0
    clock = asyncio.get_running_loop().time
    deadline = clock() + max(0.001, float(timeout_s))
    getter: asyncio.Task[OutputChunk | object] | None = None
    most: float | None = None
    quiet = 0.0
    try:
        while finished < 2:
            now = clock()
            if proc.returncode is None:
                if now >= deadline:
                    yield OutputChunk(stream="_timeout", text="")
                    return
                give_up = deadline
            else:
                if most is None:
                    most = now + _MOST_AFTER_EXIT_S
                    quiet = now + _QUIET_AFTER_EXIT_S
                give_up = min(most, quiet)
                if now >= give_up:
                    return
            if getter is None:
                getter = asyncio.ensure_future(queue.get())
            await asyncio.wait({getter}, timeout=min(give_up - now, _EXIT_POLL_S))
            if not getter.done():
                continue
            item = getter.result()
            getter = None
            if item is done:
                finished += 1
            else:
                assert isinstance(item, OutputChunk)
                if most is not None:
                    quiet = clock() + _QUIET_AFTER_EXIT_S
                yield item
    finally:
        for task in tasks:
            task.cancel()
        if getter is not None:
            getter.cancel()
            await asyncio.gather(getter, return_exceptions=True)
        await asyncio.gather(*tasks, return_exceptions=True)
