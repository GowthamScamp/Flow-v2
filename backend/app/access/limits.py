"""Runaway limits for acting on the desktop (3.0, PLAN D4).

An agent that clicks can repeat a mistake fast. Three limits hold it:

- **A budget per task:** at most 150 actions, and at most 2 a second.
- **Stuck:** when the screen has not changed for 5 actions in a row, the run
  stops, since the agent is no longer getting anywhere.
- **One run on the screen:** the desktop has one mouse and one keyboard, so
  only one run acts at a time. The others wait, and say so.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

MAX_ACTIONS = 150
ACTIONS_PER_SECOND = 2.0
STUCK_AFTER = 5


class LimitReached(RuntimeError):
    """An action was refused by a runaway limit. The message is for the user."""


class ActionBudget:
    """One task's count of actions, its pace, and whether it is stuck."""

    def __init__(
        self,
        *,
        max_actions: int = MAX_ACTIONS,
        per_second: float = ACTIONS_PER_SECOND,
        stuck_after: int = STUCK_AFTER,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if max_actions < 1 or per_second <= 0 or stuck_after < 2:
            raise ValueError("limits must allow at least one action")
        self._max = max_actions
        self._gap = 1.0 / per_second
        self._stuck_after = stuck_after
        self._clock = clock
        self._sleep = sleep
        self._used = 0
        self._last: float | None = None
        self._screen: str | None = None
        self._unchanged = 0

    @property
    def used(self) -> int:
        return self._used

    @property
    def left(self) -> int:
        return self._max - self._used

    async def admit(self) -> None:
        """Count one action, waiting first when the last was too recent.

        Raises ``LimitReached`` once the task has used its actions.
        """

        if self._used >= self._max:
            raise LimitReached(
                f"This task has used its {self._max} actions on your screen. "
                "Start a new task to go on."
            )
        if self._last is not None:
            wait = self._last + self._gap - self._clock()
            if wait > 0:
                await self._sleep(wait)
        self._last = self._clock()
        self._used += 1

    def observe(self, screen: str) -> None:
        """Note what the screen showed after an action (a digest of its state).

        Raises ``LimitReached`` when it has not changed for ``stuck_after``
        actions in a row.
        """

        if screen == self._screen:
            self._unchanged += 1
        else:
            self._screen = screen
            self._unchanged = 1
        if self._unchanged >= self._stuck_after:
            raise LimitReached(
                f"The screen has not changed for {self._stuck_after} actions, so "
                "Flow stopped: it was not getting anywhere."
            )


class ScreenLease:
    """The desktop, lent to one run at a time.

    ``hold`` waits its turn; ``on_wait`` is told when a run has to wait, so its
    window can say "Waiting for the screen".
    """

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._holder: str | None = None

    @property
    def holder(self) -> str | None:
        return self._holder

    @asynccontextmanager
    async def hold(
        self, run_id: str, *, on_wait: Callable[[str], None] | None = None
    ) -> AsyncIterator[None]:
        if self._holder == run_id:
            # The run already holds the screen: a nested action, not a new turn.
            yield
            return
        if self._lock.locked() and on_wait is not None and self._holder is not None:
            on_wait(self._holder)
        async with self._lock:
            self._holder = run_id
            try:
                yield
            finally:
                self._holder = None


#: The one desktop every run shares.
SCREEN = ScreenLease()

__all__ = [
    "ACTIONS_PER_SECOND",
    "MAX_ACTIONS",
    "SCREEN",
    "STUCK_AFTER",
    "ActionBudget",
    "LimitReached",
    "ScreenLease",
]
