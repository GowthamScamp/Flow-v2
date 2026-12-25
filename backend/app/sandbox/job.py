"""Windows Job Objects: a command and all it starts, as one thing to limit and end.

``taskkill /T`` walks parent links, so it misses a child whose parent has already
exited and takes a moment to run, and nothing at all ends a command's processes if
Flow itself crashes. A job has none of those gaps: its processes stay in it wherever
they were started, terminating it is immediate, and when the last handle closes, by
Flow's exit or by Flow's death, Windows ends whatever is left.

This is limits and clean-up, not isolation: a process in a job can still read and
write what the user can.
"""

from __future__ import annotations

import ctypes
import functools
import logging
import sys
from collections.abc import Iterator
from ctypes import wintypes
from typing import Any

logger = logging.getLogger(__name__)

_GIB = 1024**3
#: A command may use half this machine's memory, and always this much.
_MIN_MEMORY_LIMIT = 2 * _GIB


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    )


class _IoCounters(ctypes.Structure):
    _fields_ = (
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    )


class _ExtendedLimits(ctypes.Structure):
    _fields_ = (
        ("BasicLimitInformation", _BasicLimits),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    )


class _MemoryStatus(ctypes.Structure):
    _fields_ = (
        ("dwLength", wintypes.DWORD),
        ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_uint64),
        ("ullAvailPhys", ctypes.c_uint64),
        ("ullTotalPageFile", ctypes.c_uint64),
        ("ullAvailPageFile", ctypes.c_uint64),
        ("ullTotalVirtual", ctypes.c_uint64),
        ("ullAvailVirtual", ctypes.c_uint64),
        ("ullAvailExtendedVirtual", ctypes.c_uint64),
    )


class _ProcessEntry(ctypes.Structure):
    _fields_ = (
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * wintypes.MAX_PATH),
    )


_EXTENDED_LIMIT_INFORMATION = 9
_LIMIT_JOB_MEMORY = 0x200
_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_PROCESS_TERMINATE = 0x0001
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_SNAPSHOT_PROCESSES = 0x2
_NO_SNAPSHOT = ctypes.c_void_p(-1).value


@functools.cache
def _kernel32() -> Any:
    if sys.platform != "win32":
        raise OSError("Job Objects are a Windows feature")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        wintypes.LPVOID,
        wintypes.DWORD,
    )
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.IsProcessInJob.argtypes = (
        wintypes.HANDLE,
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.BOOL),
    )
    kernel32.IsProcessInJob.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = (
        wintypes.HANDLE,
        *(ctypes.POINTER(wintypes.FILETIME),) * 4,
    )
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    kernel32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    for walk in (kernel32.Process32FirstW, kernel32.Process32NextW):
        walk.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))
        walk.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.GlobalMemoryStatusEx.argtypes = (ctypes.POINTER(_MemoryStatus),)
    kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL
    return kernel32


def memory_limit_bytes() -> int:
    """How much memory one command and its children may commit between them."""

    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    if not _kernel32().GlobalMemoryStatusEx(ctypes.byref(status)):
        return _MIN_MEMORY_LIMIT
    return max(_MIN_MEMORY_LIMIT, int(status.ullTotalPhys) // 2)


class CommandJob:
    """One command's job. Closing it ends whatever the command left running."""

    def __init__(self, handle: int) -> None:
        self._handle: int | None = handle

    def terminate(self) -> bool:
        """End every process in the job, now. False when that could not be done."""

        if self._handle is None:
            return False
        return bool(_kernel32().TerminateJobObject(self._handle, 1))

    def close(self) -> None:
        handle, self._handle = self._handle, None
        if handle is not None:
            _kernel32().CloseHandle(handle)


def _parents() -> Iterator[tuple[int, int]]:
    """Every process there is, with the one that started it."""

    kernel32 = _kernel32()
    snapshot = kernel32.CreateToolhelp32Snapshot(_SNAPSHOT_PROCESSES, 0)
    if snapshot in (None, _NO_SNAPSHOT):
        return
    entry = _ProcessEntry()
    entry.dwSize = ctypes.sizeof(_ProcessEntry)
    try:
        more = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            yield int(entry.th32ProcessID), int(entry.th32ParentProcessID)
            more = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)


def _started(process: int) -> int | None:
    """When a process began, on Windows's own clock."""

    times = [wintypes.FILETIME() for _ in range(4)]
    if not _kernel32().GetProcessTimes(process, *map(ctypes.byref, times)):
        return None
    return int(times[0].dwHighDateTime) << 32 | int(times[0].dwLowDateTime)


def _take_in_children(job: int, pid: int, started: int) -> int:
    """Put in the job what a process began before it was in the job itself.

    A child is in its parent's job only if the parent already was. On a busy computer
    a shell has often started the command by then, which was then left running after
    Stop. Those begun later join by themselves, so this ends as soon as a look finds
    nothing new. Returns how many it took in.
    """

    kernel32 = _kernel32()
    began = {pid: started}
    taken = 0
    looking = True
    while looking:
        looking = False
        for child, parent in list(_parents()):
            if parent not in began or child in began:
                continue
            process = kernel32.OpenProcess(
                _PROCESS_SET_QUOTA
                | _PROCESS_TERMINATE
                | _PROCESS_QUERY_LIMITED_INFORMATION,
                False,
                child,
            )
            if not process:
                continue
            try:
                since = _started(process)
                # Windows gives the number of an ended process to a new one. What the
                # ended one left running still names it, and is not ours to end.
                if since is None or since < began[parent]:
                    continue
                began[child] = since
                looking = True
                inside = wintypes.BOOL()
                kernel32.IsProcessInJob(process, job, ctypes.byref(inside))
                if inside or kernel32.AssignProcessToJobObject(job, process):
                    taken += 1
            finally:
                kernel32.CloseHandle(process)
    return taken


def contain(pid: int) -> CommandJob | None:
    """Put a just-started process, and what it has started so far, in a job.

    None where there are no jobs, or if this one could not be set up. Nothing
    depends on it: the caller still has ``terminate_process_tree``.
    """

    if sys.platform != "win32":
        return None
    kernel32 = _kernel32()
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        logger.warning("No job for a command: error %s", ctypes.get_last_error())
        return None
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = (
        _LIMIT_KILL_ON_JOB_CLOSE | _LIMIT_JOB_MEMORY
    )
    limits.JobMemoryLimit = memory_limit_bytes()
    process = None
    try:
        if not kernel32.SetInformationJobObject(
            job,
            _EXTENDED_LIMIT_INFORMATION,
            ctypes.byref(limits),
            ctypes.sizeof(limits),
        ):
            raise ctypes.WinError(ctypes.get_last_error())
        process = kernel32.OpenProcess(
            _PROCESS_SET_QUOTA
            | _PROCESS_TERMINATE
            | _PROCESS_QUERY_LIMITED_INFORMATION,
            False,
            pid,
        )
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        # It may have finished already, and have left something running.
        inside = kernel32.AssignProcessToJobObject(job, process)
        refused = ctypes.get_last_error()
        started = _started(process)
        children = 0 if started is None else _take_in_children(job, pid, started)
        if not inside and not children:
            raise ctypes.WinError(refused)
    except OSError as cause:
        logger.info("No job for process %s: %s", pid, cause)
        kernel32.CloseHandle(job)
        return None
    finally:
        if process:
            kernel32.CloseHandle(process)
    return CommandJob(job)


__all__ = ["CommandJob", "contain", "memory_limit_bytes"]
