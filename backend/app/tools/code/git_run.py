"""Run one git command: the git tool's own, and the questions asked before a command
shows what is in a repository's history."""

from __future__ import annotations

import asyncio
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ...sandbox.git_reading import reading_environment
from ...sandbox.job import contain
from ...sandbox.process import (
    end_command,
    scrubbed_environment,
    subprocess_group_options,
)

MAX_OUTPUT_CHARS = 120_000
#: Once git has exited, how long to wait for output still on its way. What it left
#: running in the background (its own clean-up, a hook's server) may hold it open.
_AFTER_EXIT_SECONDS = 1.0
#: Names as they are: quoted and escaped, one with an accent named no file. And no
#: program of the repository's own choosing runs just to look at it.
_SETTINGS = (
    "-c",
    "core.quotePath=false",
    "-c",
    "core.fsmonitor=false",
    "-c",
    "color.status=false",
    "-c",
    "status.relativePaths=true",
)
#: What only looks, and so runs nothing the repository names (git_reading.py).
_READS = frozenset(
    {
        "branch",
        "diff",
        "for-each-ref",
        "log",
        "ls-files",
        "rev-parse",
        "show",
        "status",
    }
)


@dataclass(frozen=True)
class _Done:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


async def run_git(git: str, workspace: Path, argv: list[str], limit: float) -> _Done:
    """Run git, and end it with everything it started: stopping the turn or the
    time limit used to leave a commit's hooks running."""

    env = {
        **scrubbed_environment(),
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_PAGER": "",
        # Looking must not take the lock the user's own git needs.
        "GIT_OPTIONAL_LOCKS": "0",
    }
    if argv[0] in _READS:
        try:
            env = await asyncio.to_thread(reading_environment, git, workspace, env)
        except subprocess.SubprocessError as exc:
            raise OSError(f"its settings could not be read ({exc})") from exc
    options = subprocess_group_options()
    if "creationflags" in options:
        options["creationflags"] |= getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = await asyncio.create_subprocess_exec(
        git,
        *_SETTINGS,
        *argv,
        cwd=workspace,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=env,
        **options,
    )
    job = contain(process.pid)
    kept = (bytearray(), bytearray())

    async def read(reader: asyncio.StreamReader | None, into: bytearray) -> None:
        while reader is not None and (chunk := await reader.read(65_536)):
            # Four bytes is the longest character: enough for the text shown.
            into += chunk[: max(0, MAX_OUTPUT_CHARS * 4 + 4 - len(into))]

    reading = asyncio.gather(
        read(process.stdout, kept[0]), read(process.stderr, kept[1])
    )
    clock = asyncio.get_running_loop().time
    deadline, timed_out = clock() + limit, False
    after_exit: float | None = None
    try:
        while not reading.done():
            if process.returncode is not None:
                after_exit = after_exit or clock() + _AFTER_EXIT_SECONDS
                if clock() >= after_exit:
                    break
            elif clock() >= deadline:
                timed_out = True
                break
            await asyncio.wait({reading}, timeout=0.1)
        if not timed_out and process.returncode is None:
            await asyncio.wait_for(process.wait(), timeout=_AFTER_EXIT_SECONDS)
    except TimeoutError:
        timed_out = True
    finally:
        reading.cancel()
        await asyncio.gather(reading, return_exceptions=True)
        await end_command(process, job)
    out, err = (bytes(part).decode("utf-8", errors="replace") for part in kept)
    return _Done(process.returncode, out, err, timed_out)


__all__ = ["MAX_OUTPUT_CHARS", "run_git"]
