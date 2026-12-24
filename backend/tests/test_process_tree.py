"""A server Flow starts must not outlive it, even when Flow is killed."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from app.process_tree import end_with_flow

BACKEND = Path(__file__).resolve().parents[1]
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Job Objects")

#: Stands in for Flow: it starts a "server", which starts a "runner", ties the
#: server to itself or not, and waits to be killed. The server runs on the base
#: interpreter: a virtual environment's python.exe is a launcher that starts the
#: real one at once, before it can be tied. ``ollama.exe`` is no launcher.
_FLOW = """
import subprocess, sys, time
from app.process_tree import end_with_flow

python = sys._base_executable
runner = "import time; time.sleep(60)"
server = (
    "import subprocess, sys, time\\n"
    f"child = subprocess.Popen([{python!r}, '-c', {runner!r}])\\n"
    "print(child.pid, flush=True)\\n"
    "time.sleep(60)"
)
gate = "input();" + "exec(" + repr(server) + ")"
process = subprocess.Popen(
    [python, "-c", gate], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    text=True,
)
tie = end_with_flow(process.pid) if sys.argv[1] == "tied" else None
process.stdin.write("go\\n"); process.stdin.flush()
print(process.pid, process.stdout.readline().strip(), flush=True)
time.sleep(60)
"""


def _running(pid: int) -> bool:
    listing = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"],
        capture_output=True,
        text=True,
        check=False,
    )
    return f'"{pid}"' in listing.stdout


def _gone(pid: int, seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not _running(pid):
            return True
        time.sleep(0.1)
    return False


@windows_only
@pytest.mark.parametrize("tied", [True, False])
def test_killing_flow_ends_the_server_it_started_and_its_runner(tied: bool):
    flow = subprocess.Popen(
        [sys.executable, "-c", _FLOW, "tied" if tied else "untied"],
        cwd=BACKEND,
        stdout=subprocess.PIPE,
        text=True,
    )
    pids: list[int] = []
    try:
        assert flow.stdout is not None
        pids = [int(pid) for pid in flow.stdout.readline().split()]
        assert len(pids) == 2 and all(_running(pid) for pid in pids)

        # As a crash does: no clean-up of its own, and nothing for its children.
        flow.kill()
        flow.wait(timeout=10)

        if tied:
            assert all(_gone(pid) for pid in pids)
        else:
            # What used to happen, so the test proves the tie and not the kill.
            assert all(_running(pid) for pid in pids)
    finally:
        flow.kill()
        flow.wait(timeout=10)
        if flow.stdout is not None:
            flow.stdout.close()
        for pid in pids:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"], capture_output=True, check=False
            )


@windows_only
def test_a_process_that_has_ended_cannot_be_tied_and_that_is_no_error():
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait(timeout=30)
    assert end_with_flow(finished.pid) is None


@pytest.mark.skipif(sys.platform == "win32", reason="there are no jobs elsewhere")
def test_there_is_nothing_to_tie_without_jobs():
    assert end_with_flow(1) is None
