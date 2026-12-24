"""The research run's clock: stage deadlines measured from the user's message.

The clock is a ceiling, not a schedule (ADR-058): a stage ends as soon as its
work is done, and at the latest by its point on the clock -- Standard's last
stage by 215 s of a 240 s budget, Deep's by 575 s of 600 (presets.py). Work
still running then is cancelled and the stage's fallback -- a result computed
without the model, or with what already came back -- stands in. A timeout
makes a result thinner; it never fails the run. Stop cancels the stage at once.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Literal, TypeVar

from ..agent.cancel import CancelToken

_log = logging.getLogger(__name__)
_T = TypeVar("_T")


class RunStopped(Exception):
    """The user pressed Stop."""


@dataclass
class StageRecord:
    """How one stage went, for the run's timing record."""

    name: str
    started_s: float
    ended_s: float = 0.0
    #: "ok", "deadline" (cut off, fallback used), "failed" (fallback used)
    outcome: str = "ok"


@dataclass
class RunClock:
    #: The ceiling the answer is due by (Standard 240 s, Deep 600 s).
    budget_s: float
    #: Past this, nothing new starts and the best answer so far is delivered.
    hard_stop_s: float
    clock: Callable[[], float] = time.monotonic
    started: float = field(default=0.0)
    stages: list[StageRecord] = field(default_factory=list)
    #: Seconds the run jumped ahead when the user chose Write now.
    skew: float = 0.0
    _wake: asyncio.Event | None = field(default=None, repr=False)
    #: When the clock was stopped to wait for the user, while it is.
    _paused_at: float | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if not self.started:
            self.started = self.clock()

    def elapsed(self) -> float:
        now = self.clock() if self._paused_at is None else self._paused_at
        return now - self.started + self.skew

    @contextmanager
    def paused(self) -> Iterator[None]:
        """Stand still while the user answers a question. The run's stages are
        seconds on this clock, so an approval given after a minute used to find
        the search's time already gone, and the run searched nothing."""

        self._paused_at = self.clock()
        try:
            yield
        finally:
            self.started += self.clock() - self._paused_at
            self._paused_at = None

    def woken(self) -> asyncio.Event:
        """Set when the clock jumps ahead; a stage waiting on it re-checks
        its deadline."""

        if self._wake is None:
            self._wake = asyncio.Event()
        return self._wake

    def hurry(self, to_s: float) -> bool:
        """Write now (ADR-058): jump the clock to ``to_s``, the moment the
        writing starts, so every stage before it ends with what it has and
        the writer keeps its full share. False when that moment has passed."""

        ahead = to_s - self.elapsed()
        if ahead <= 0:
            return False
        self.skew += ahead
        if self._wake is not None:
            self._wake.set()
            self._wake = None
        return True

    def until(self, at_s: float) -> float:
        """Seconds left before ``at_s`` on this run's clock (never past the
        hard stop)."""

        return max(0.0, min(at_s, self.hard_stop_s) - self.elapsed())

    def remaining(self) -> float:
        return self.until(self.hard_stop_s)

    @property
    def past_hard_stop(self) -> bool:
        return self.remaining() <= 0.0

    def timings(self) -> list[dict[str, object]]:
        return [
            {
                "stage": item.name,
                "start_s": round(item.started_s, 2),
                "end_s": round(item.ended_s, 2),
                "outcome": item.outcome,
            }
            for item in self.stages
        ]


async def run_stage(
    clock: RunClock,
    name: str,
    ends_at_s: float,
    work: Callable[[], Awaitable[_T]],
    fallback: Callable[[], _T],
    cancel: CancelToken,
) -> _T:
    """``work()`` until ``ends_at_s`` on the clock, else ``fallback()``.

    An exception in the work is logged and answered by the fallback too: a
    stage going wrong costs that stage's quality, not the run.
    """

    record = StageRecord(name, clock.elapsed())
    clock.stages.append(record)
    if cancel.cancelled:
        raise RunStopped
    budget = clock.until(ends_at_s)
    if budget <= 0.0:
        record.outcome = "deadline"
        record.ended_s = clock.elapsed()
        return fallback()
    task: asyncio.Task[_T] = asyncio.ensure_future(work())
    stopper = asyncio.ensure_future(cancel.wait())
    waker: asyncio.Task[Literal[True]] | None = None
    try:
        while True:
            waker = asyncio.ensure_future(clock.woken().wait())
            done, _ = await asyncio.wait(
                {task, stopper, waker},
                timeout=budget,
                return_when=asyncio.FIRST_COMPLETED,
            )
            waker.cancel()
            if task in done or stopper in done or waker not in done:
                break
            # Write now moved the clock: past this stage's end, it ends.
            budget = clock.until(ends_at_s)
            if budget <= 0.0:
                break
    except BaseException:
        task.cancel()
        stopper.cancel()
        if waker is not None:
            waker.cancel()
        await asyncio.gather(
            task, stopper, *([waker] if waker else []), return_exceptions=True
        )
        raise
    stopper.cancel()
    await asyncio.gather(stopper, *([waker] if waker else []), return_exceptions=True)
    record.ended_s = clock.elapsed()
    if task not in done:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        if cancel.cancelled:
            raise RunStopped
        record.outcome = "deadline"
        return fallback()
    try:
        return task.result()
    except RunStopped:
        raise
    except Exception:
        _log.warning(
            "Research stage %s failed; using its fallback", name, exc_info=True
        )
        record.outcome = "failed"
        return fallback()


async def bounded(work: Awaitable[_T], seconds: float) -> _T | None:
    """``work`` within ``seconds``, else None (one search, one extract)."""

    if seconds <= 0:
        if asyncio.iscoroutine(work):
            work.close()
        elif isinstance(work, asyncio.Future):
            # Already under way: it ends here too, not some time later.
            work.cancel()
        return None
    try:
        async with asyncio.timeout(seconds):
            return await work
    except TimeoutError:
        return None


__all__ = ["RunClock", "RunStopped", "StageRecord", "bounded", "run_stage"]
