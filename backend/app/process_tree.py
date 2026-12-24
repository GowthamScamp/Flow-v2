"""Stopping a child process together with everything it started.

A server Flow launches (``ollama serve``) can start runner processes of its
own; stopping only the parent would orphan them, and they would keep the
model in memory. Windows has no process groups to signal, so its tree is
ended with ``taskkill /T``; POSIX children are given their own session at
launch and the whole group is signalled.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import cast

WINDOWS_TERMINATION_TIMEOUT_SECONDS = 5.0


def is_windows() -> bool:
    return os.name == "nt"


async def terminate_posix_process_group(
    process: asyncio.subprocess.Process,
    *,
    graceful_timeout: float = 10.0,
    kill_timeout: float = WINDOWS_TERMINATION_TIMEOUT_SECONDS,
) -> str | None:
    """Signal the whole process group, then reap it.

    Both stages target the group, so runner processes the server forked go
    with it; the direct handle is the fallback for a child that was never
    given its own session. Returns a warning when the group outlived the kill.
    """

    if process.returncode is not None:
        return None

    def signal_group(number: int) -> bool:
        if sys.platform == "win32":
            return False
        try:
            os.killpg(os.getpgid(process.pid), number)
            return True
        except (ProcessLookupError, PermissionError, OSError):
            return False

    if graceful_timeout > 0:
        if not signal_group(15):
            try:
                process.terminate()
            except (ProcessLookupError, OSError):
                return None
        try:
            await asyncio.wait_for(process.wait(), timeout=graceful_timeout)
            return None
        except TimeoutError:
            logging.getLogger(__name__).debug(
                "Process group ignored SIGTERM; escalating", exc_info=True
            )

    if not signal_group(9):
        try:
            process.kill()
        except (ProcessLookupError, OSError):
            return None
    try:
        await asyncio.wait_for(process.wait(), timeout=max(0.001, kill_timeout))
    except TimeoutError:
        return "the process group did not exit after forced termination"
    return None


async def terminate_windows_process_tree(
    process: asyncio.subprocess.Process,
    *,
    timeout_seconds: float = WINDOWS_TERMINATION_TIMEOUT_SECONDS,
) -> str | None:
    """Terminate a Windows process tree without letting taskkill hang shutdown."""

    if process.returncode is not None:
        return None
    timeout = max(0.001, float(timeout_seconds))
    deadline = asyncio.get_running_loop().time() + timeout
    taskkill_deadline = asyncio.get_running_loop().time() + max(0.001, timeout * 0.6)
    taskkill: asyncio.subprocess.Process | None = None
    warning: str | None = None
    try:
        taskkill = await asyncio.wait_for(
            asyncio.create_subprocess_exec(
                taskkill_executable(),
                "/PID",
                str(process.pid),
                "/T",
                "/F",
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                stdin=asyncio.subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ),
            timeout=max(0.001, taskkill_deadline - asyncio.get_running_loop().time()),
        )
        await asyncio.wait_for(
            taskkill.wait(),
            timeout=max(0.001, taskkill_deadline - asyncio.get_running_loop().time()),
        )
        if taskkill.returncode:
            warning = (
                f"taskkill exited with code {taskkill.returncode}; "
                "used direct kill fallback"
            )
    except TimeoutError:
        warning = "taskkill timed out; used direct kill fallback"
        if taskkill is not None and taskkill.returncode is None:
            taskkill.kill()
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining > 0:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(
                        taskkill.wait(), timeout=min(0.25, remaining)
                    )
    except (FileNotFoundError, OSError) as exc:
        warning = (
            f"taskkill could not start ({str(exc)[:500]}); used direct kill fallback"
        )

    remaining = deadline - asyncio.get_running_loop().time()
    if process.returncode is None and (warning or remaining <= 0):
        with contextlib.suppress(ProcessLookupError, OSError):
            process.kill()
    if process.returncode is None and remaining > 0:
        try:
            await asyncio.wait_for(process.wait(), timeout=max(0.001, remaining * 0.5))
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError, OSError):
                process.kill()
            warning = (
                warning
                or "process did not exit after taskkill; used direct kill fallback"
            )
            remaining = deadline - asyncio.get_running_loop().time()
            if process.returncode is None and remaining > 0:
                try:
                    await asyncio.wait_for(process.wait(), timeout=remaining)
                except TimeoutError:
                    warning = (
                        f"{warning}; process handle did not report exit "
                        "before cleanup deadline"
                    )
    return warning


async def terminate_process_tree(
    process: asyncio.subprocess.Process, *, graceful_timeout: float = 10.0
) -> str | None:
    """Stop ``process`` and its children on this platform; a warning, or None.

    ``graceful_timeout`` is how long a POSIX group may take to exit after
    SIGTERM before it is killed; Windows ends the tree at once.
    """

    if is_windows():
        return await terminate_windows_process_tree(process)
    return await terminate_posix_process_group(
        process, graceful_timeout=graceful_timeout
    )


def end_with_flow(pid: int) -> object | None:
    """Have Windows end a process and all it starts when Flow ends, however it ends.

    For a server meant to run as long as Flow does. The process joins a job
    whose only handle Flow holds, so Windows closes it with Flow even after a
    crash. There is no memory limit, unlike a command's job (sandbox/job.py): a
    model may rightly fill most of the memory.

    Keep what this returns for as long as the process may run: letting go of it
    ends the process. None where there are no jobs, or this one could not be set
    up; the process then runs untied, as ``terminate_process_tree`` finds it.
    """

    if os.name != "nt":
        return None
    try:
        import win32api
        import win32con
        import win32job

        # types-pywin32 declares CreateJobObject as returning None.
        create_job = cast(Callable[[None, str], int], win32job.CreateJobObject)
        job = create_job(None, "")
        limits = win32job.QueryInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation
        )
        limits["BasicLimitInformation"]["LimitFlags"] |= (
            win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        )
        win32job.SetInformationJobObject(
            job, win32job.JobObjectExtendedLimitInformation, limits
        )
        process = win32api.OpenProcess(
            win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid
        )
        try:
            win32job.AssignProcessToJobObject(job, process)
        finally:
            win32api.CloseHandle(process)
        return job
    except Exception:
        # The process may simply have finished already.
        logging.getLogger(__name__).warning(
            "Process %s is not tied to Flow and could outlive a crash",
            pid,
            exc_info=True,
        )
        return None


def taskkill_executable() -> str:
    system_root = os.environ.get("SYSTEMROOT") or os.environ.get("WINDIR")
    if system_root:
        candidate = Path(system_root) / "System32" / "taskkill.exe"
        if candidate.is_file():
            return str(candidate)
    return shutil.which("taskkill.exe") or "taskkill.exe"


__all__ = [
    "end_with_flow",
    "is_windows",
    "taskkill_executable",
    "terminate_posix_process_group",
    "terminate_process_tree",
    "terminate_windows_process_tree",
]
