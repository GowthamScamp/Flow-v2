"""A command and everything it starts end together.

``taskkill /T`` follows parent links, so it misses a child whose parent has gone,
and a server a command left behind kept the tool waiting until its timeout, because
the child still held the output pipe. The job tests run real process trees.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.agent.cancel import CancelToken, until_cancelled
from app.sandbox import job as job_module
from app.sandbox.job import contain
from app.sandbox.local_sandbox import LocalSandbox
from app.sandbox.pty_process import pty_available
from app.sandbox.shell import host_shell

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Job Objects")


def _alive(pid: int) -> bool:
    listing = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
        capture_output=True,
        text=True,
        check=False,
    )
    return f'"{pid}"' in listing.stdout


async def _gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _alive(pid):
            return True
        await asyncio.sleep(0.1)
    return False


def _tree(tmp_path: Path, *, parent_stays: bool) -> str:
    """A command that starts a child which records its pid and sleeps on."""

    script = tmp_path / "tree.py"
    script.write_text(
        "import subprocess, sys, time\n"
        "sleeper = [sys.executable, '-c', 'import time; time.sleep(120)']\n"
        "child = subprocess.Popen(sleeper)\n"
        "open('child.pid', 'w').write(str(child.pid))\n"
        "print('started', flush=True)\n"
        + ("time.sleep(120)\n" if parent_stays else ""),
        encoding="utf-8",
    )
    return "python tree.py"


async def _child_pid(tmp_path: Path) -> int:
    marker = tmp_path / "child.pid"
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if marker.is_file() and (text := marker.read_text(encoding="utf-8")):
            return int(text)
        await asyncio.sleep(0.05)
    raise AssertionError("the command never started its child")


def _boxes(tmp_path: Path) -> list[LocalSandbox]:
    boxes = [LocalSandbox(tmp_path)]
    if pty_available() and host_shell().kind == "bash":
        boxes.append(LocalSandbox(tmp_path, use_pty=True))
    return boxes


@windows_only
@pytest.mark.asyncio
async def test_a_timeout_ends_the_whole_tree(tmp_path: Path) -> None:
    for box in _boxes(tmp_path):
        (tmp_path / "child.pid").unlink(missing_ok=True)
        run = asyncio.create_task(
            box.run(_tree(tmp_path, parent_stays=True), timeout_s=10)
        )
        child = await _child_pid(tmp_path)
        assert _alive(child)
        result = await run
        assert result.timed_out
        assert await _gone(child)


@windows_only
@pytest.mark.asyncio
async def test_stop_ends_the_whole_tree_quickly(tmp_path: Path) -> None:
    for box in _boxes(tmp_path):
        (tmp_path / "child.pid").unlink(missing_ok=True)
        token = CancelToken()
        run = asyncio.create_task(
            until_cancelled(
                box.run(_tree(tmp_path, parent_stays=True), timeout_s=120), token
            )
        )
        child = await _child_pid(tmp_path)
        started = time.monotonic()
        token.cancel()
        assert await run is None
        # The design's target is one second; this machine may be busy.
        assert time.monotonic() - started < 3
        assert await _gone(child)


@windows_only
@pytest.mark.asyncio
async def test_what_a_command_leaves_behind_ends_with_it(tmp_path: Path) -> None:
    box = LocalSandbox(tmp_path)
    started = time.monotonic()
    result = await box.run(_tree(tmp_path, parent_stays=False), timeout_s=60)
    child = await _child_pid(tmp_path)

    assert result.exit_code == 0
    assert "started" in result.stdout
    assert await _gone(child)
    # The child held the output pipe, and the tool used to wait out its timeout.
    assert time.monotonic() - started < 30


@pytest.mark.asyncio
async def test_a_command_in_the_background_does_not_hold_the_tool(
    tmp_path: Path,
) -> None:
    if host_shell().kind != "bash":
        pytest.skip("commands here run in PowerShell")
    started = time.monotonic()
    result = await LocalSandbox(tmp_path).run("sleep 60 & echo started", timeout_s=45)
    assert not result.timed_out
    assert result.exit_code == 0
    assert "started" in result.stdout
    assert time.monotonic() - started < 30


@pytest.mark.asyncio
async def test_a_command_with_a_leftover_child_releases_its_pipes(
    tmp_path: Path,
) -> None:
    if host_shell().kind != "bash":
        pytest.skip("commands here run in PowerShell")
    box = LocalSandbox(tmp_path)
    await box.run("sleep 60 & echo started", timeout_s=45)
    process = box._last_proc
    assert process is not None
    # Not wait(): it returns at once for a process that has already exited, whatever
    # its pipes are doing. Left open, they outlive the event loop in a test run.
    assert process.stdout is not None and process.stderr is not None
    assert process.stdout.at_eof()
    assert process.stderr.at_eof()


@pytest.mark.asyncio
async def test_output_written_just_before_exit_is_not_lost(tmp_path: Path) -> None:
    result = await LocalSandbox(tmp_path).run(
        "python -c \"print('x' * 200000)\"", timeout_s=30
    )
    assert result.exit_code == 0
    assert result.stdout.rstrip().endswith("x")
    assert "more chars" in result.stdout


@windows_only
@pytest.mark.asyncio
async def test_a_command_cannot_take_all_the_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(job_module, "memory_limit_bytes", lambda: 200 * 1024**2)
    result = await LocalSandbox(tmp_path).run(
        "python -c \"x = bytearray(600 * 1024 * 1024); print('allocated')\"",
        timeout_s=60,
    )
    assert result.exit_code != 0
    assert "allocated" not in result.stdout
    assert "MemoryError" in result.stderr + result.stdout


@windows_only
def test_the_memory_limit_leaves_room_for_real_work() -> None:
    assert job_module.memory_limit_bytes() >= 2 * 1024**3


@windows_only
def test_a_process_already_gone_is_not_an_error() -> None:
    finished = subprocess.Popen([sys.executable, "-c", ""])
    finished.wait()
    assert contain(finished.pid) is None


def _begin(*arguments: str, folder: Path | None = None) -> subprocess.Popen[bytes]:
    # Not the one of a virtual environment: on Windows that only starts the real one,
    # and is gone when it is.
    python = getattr(sys, "_base_executable", sys.executable)
    return subprocess.Popen([python, *arguments], cwd=folder)


async def _child_of(command: subprocess.Popen[bytes], folder: Path) -> int:
    for _ in range(100):
        recorded = folder / "child.pid"
        if recorded.exists() and (pid := recorded.read_text()):
            return int(pid)
        await asyncio.sleep(0.05)
    command.kill()
    raise AssertionError("the child did not start")


@windows_only
@pytest.mark.asyncio
@pytest.mark.parametrize("parent_stays", [True, False])
async def test_a_child_begun_before_the_job_ends_with_it(
    tmp_path: Path, parent_stays: bool
) -> None:
    _tree(tmp_path, parent_stays=parent_stays)
    command = _begin("tree.py", folder=tmp_path)
    child = await _child_of(command, tmp_path)
    if not parent_stays:
        command.wait(timeout=10)
    # As on a computer so busy that Flow gets to it only now.
    job = contain(command.pid)
    assert job is not None
    job.terminate()
    command.wait(timeout=10)
    assert await _gone(child)
    job.close()


@windows_only
def test_a_child_older_than_the_command_is_not_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """What an ended program left running still names the number the command now has."""

    others = _begin("-c", "import time; time.sleep(60)")
    command = _begin("-c", "import time; time.sleep(60)")
    monkeypatch.setattr(
        job_module, "_parents", lambda: iter([(others.pid, command.pid)])
    )
    job = contain(command.pid)
    assert job is not None
    try:
        job.terminate()
        command.wait(timeout=10)
        assert others.poll() is None
    finally:
        job.close()
        others.kill()
        others.wait()


def test_ending_a_job_twice_is_harmless() -> None:
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
    )
    job = contain(process.pid)
    if job is None:
        process.kill()
        process.wait()
        pytest.skip("no Job Objects here")
    assert job.terminate()
    process.wait(timeout=10)
    job.close()
    job.close()
    assert not job.terminate()
