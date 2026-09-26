"""Fire-and-forget work started by a session must stay referenced and reported.

Opening a coding session starts the code-graph build in the background so the
session never waits on indexing. It was started with a bare
``asyncio.create_task(...)`` whose result nobody kept. The event loop holds
only a weak reference to a task, so an unreferenced one can be collected
mid-run, and if it raised, the error surfaced -- at best -- as "Task exception
was never retrieved" at interpreter exit, long after anyone could act on it.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from app import ws


@pytest.mark.asyncio
async def test_a_background_task_is_held_until_it_finishes():
    release = asyncio.Event()

    async def work():
        await release.wait()

    task = ws._spawn_background(work(), label="graph build")

    assert task in ws._BACKGROUND_TASKS
    release.set()
    await task
    await asyncio.sleep(0)
    assert task not in ws._BACKGROUND_TASKS


@pytest.mark.asyncio
async def test_a_failed_background_task_is_logged_not_lost(caplog):
    async def work():
        raise RuntimeError("graphify exited with status 2")

    with caplog.at_level(logging.WARNING, logger="open_friday.ws"):
        task = ws._spawn_background(work(), label="graph build")
        with pytest.raises(RuntimeError):
            await task
        await asyncio.sleep(0)

    assert task not in ws._BACKGROUND_TASKS
    assert any(
        "graph build" in record.getMessage() and "status 2" in record.getMessage()
        for record in caplog.records
    )


@pytest.mark.asyncio
async def test_a_cancelled_background_task_is_not_reported_as_a_failure(caplog):
    async def work():
        await asyncio.sleep(3600)

    with caplog.at_level(logging.WARNING, logger="open_friday.ws"):
        task = ws._spawn_background(work(), label="graph build")
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)

    assert task not in ws._BACKGROUND_TASKS
    assert caplog.records == []
