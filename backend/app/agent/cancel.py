"""
Cooperative cancellation for a running turn — the backend half of the UI's Stop
button.

A ``CancelToken`` is a one-shot flag the driver (the WebSocket connection, the
harness) can trip from *outside* the loop; the loop checks it at its own safe
points and ends the turn gracefully. It is deliberately cooperative rather than a
hard task-kill: the loop only ever stops between a model call and the next round,
or between tool calls — never in the middle of appending a tool observation — so
the conversation history stays wire-valid (every ``tool`` message still follows
the ``assistant`` message that requested it). A half-torn history would 400 on the
next real request; a cooperative stop can't produce one.
"""

from __future__ import annotations

import asyncio
from collections.abc import Coroutine
from typing import Any, TypeVar

_T = TypeVar("_T")


class CancelToken:
    """A tripwire the loop polls to know it should stop after the current step."""

    __slots__ = ("_cancelled", "_event")

    def __init__(self) -> None:
        self._cancelled = False
        self._event = asyncio.Event()

    def cancel(self) -> None:
        """Request cancellation. Idempotent; safe to call from another task."""
        self._cancelled = True
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    async def wait(self) -> None:
        """Wait until cancellation is requested.

        This lets model streams and tool executions race their current operation
        against Stop instead of waiting for the next cooperative polling point.
        """
        await self._event.wait()


async def until_cancelled(
    work: Coroutine[Any, Any, _T], cancel: CancelToken | None
) -> _T | None:
    """Run ``work`` until it finishes or Stop is pressed; None if it was stopped.

    Stopping cancels it and waits for it to end, so what it started (a command's
    process tree, say) is gone by the time this returns.
    """

    if cancel is None:
        return await work
    task = asyncio.ensure_future(work)
    stopper = asyncio.ensure_future(cancel.wait())
    try:
        await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        stopper.cancel()
        task_running = not task.done()
        if task_running:
            task.cancel()
        await asyncio.gather(task, stopper, return_exceptions=True)
    return None if task_running or task.cancelled() else task.result()
