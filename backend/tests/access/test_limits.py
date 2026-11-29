"""Runaway limits on the desktop: the budget, the pace, stuck, one screen."""

from __future__ import annotations

import asyncio

import pytest

from app.access.limits import ActionBudget, LimitReached, ScreenLease


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.now += seconds


def _budget(clock: _Clock, **limits: int) -> ActionBudget:
    return ActionBudget(clock=clock, sleep=clock.sleep, per_second=2.0, **limits)


@pytest.mark.asyncio
async def test_a_task_has_so_many_actions() -> None:
    clock = _Clock()
    budget = _budget(clock, max_actions=3)

    for _ in range(3):
        await budget.admit()
        clock.now += 1

    assert budget.used == 3 and budget.left == 0
    with pytest.raises(LimitReached, match="3 actions"):
        await budget.admit()


@pytest.mark.asyncio
async def test_actions_are_paced_at_two_a_second() -> None:
    clock = _Clock()
    budget = _budget(clock)

    await budget.admit()
    clock.now += 0.1
    await budget.admit()
    clock.now += 2.0
    await budget.admit()

    assert clock.slept == [0.4]


def test_an_unchanged_screen_stops_the_run() -> None:
    budget = _budget(_Clock(), stuck_after=3)

    budget.observe("a")
    budget.observe("b")
    budget.observe("b")
    with pytest.raises(LimitReached, match="not changed for 3"):
        budget.observe("b")


def test_a_change_resets_the_count() -> None:
    budget = _budget(_Clock(), stuck_after=3)

    for screen in ("a", "a", "b", "b", "a", "a"):
        budget.observe(screen)


def test_limits_must_allow_an_action() -> None:
    with pytest.raises(ValueError):
        ActionBudget(max_actions=0)
    with pytest.raises(ValueError):
        ActionBudget(per_second=0)


@pytest.mark.asyncio
async def test_one_run_on_the_screen_and_the_next_is_told_it_waits() -> None:
    lease = ScreenLease()
    order: list[str] = []
    waited: list[str] = []
    first_in = asyncio.Event()
    release = asyncio.Event()

    async def first() -> None:
        async with lease.hold("run-1"):
            order.append("1 in")
            first_in.set()
            await release.wait()
            order.append("1 out")

    async def second() -> None:
        await first_in.wait()
        async with lease.hold("run-2", on_wait=waited.append):
            order.append("2 in")

    tasks = [asyncio.create_task(first()), asyncio.create_task(second())]
    await first_in.wait()
    await asyncio.sleep(0)
    assert lease.holder == "run-1"
    release.set()
    await asyncio.gather(*tasks)

    assert order == ["1 in", "1 out", "2 in"]
    assert waited == ["run-1"]
    assert lease.holder is None


@pytest.mark.asyncio
async def test_a_run_holding_the_screen_can_act_again_inside() -> None:
    lease = ScreenLease()

    async with lease.hold("run-1"), lease.hold("run-1"):
        assert lease.holder == "run-1"
    assert lease.holder is None
