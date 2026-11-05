"""The event-loop stall watchdog names what froze the loop (B-059)."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

import pytest

from app.stall_watchdog import LoopWatchdog


def _hold_the_loop(seconds: float) -> None:
    time.sleep(seconds)


async def _run(directory: Path, block: float) -> None:
    watchdog = LoopWatchdog(
        asyncio.get_running_loop(), directory, threshold=0.3, interval=0.05
    )
    watchdog.start()
    try:
        await asyncio.sleep(0.2)
        if block:
            _hold_the_loop(block)
        await asyncio.sleep(0.4)
    finally:
        watchdog.stop()


def test_a_blocked_loop_is_reported_with_the_stuck_stack(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.stall_watchdog"):
        asyncio.run(_run(tmp_path, block=1.0))

    [dump] = list(tmp_path.glob("stall-*.log"))
    assert "_hold_the_loop" in dump.read_text(encoding="utf-8")
    [report] = [
        r.getMessage()
        for r in caplog.records
        if "event loop was blocked" in r.getMessage()
    ]
    assert "_hold_the_loop" in report and dump.name in report


def test_a_responsive_loop_leaves_no_trace(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.stall_watchdog"):
        asyncio.run(_run(tmp_path, block=0))

    assert not list(tmp_path.glob("stall-*.log"))
    assert not [r for r in caplog.records if r.name == "app.stall_watchdog"]


def test_a_computer_that_slept_is_not_a_frozen_loop(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """On Windows the clock keeps counting through sleep (B-059, B-176)."""

    asleep = [0.0]

    def clock() -> float:
        return time.monotonic() + asleep[0]

    async def run() -> None:
        watchdog = LoopWatchdog(
            asyncio.get_running_loop(),
            tmp_path,
            threshold=0.3,
            interval=0.05,
            clock=clock,
        )
        watchdog.start()
        try:
            await asyncio.sleep(0.2)
            asleep[0] += 1_052.0
            await asyncio.sleep(0.4)
        finally:
            watchdog.stop()

    with caplog.at_level(logging.INFO, logger="app.stall_watchdog"):
        asyncio.run(run())

    assert not list(tmp_path.glob("stall-*.log"))
    records = [r for r in caplog.records if r.name == "app.stall_watchdog"]
    assert [r.levelno for r in records] == [logging.INFO]
    assert "1052 s" in records[0].getMessage()
