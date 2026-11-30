"""Shared pieces for the MCP tests: a time limit for every async test."""

from __future__ import annotations

import asyncio
import functools
from collections.abc import Awaitable, Callable
from typing import ParamSpec

P = ParamSpec("P")

#: No MCP test may run longer than this: a hung read fails the test instead of
#: hanging the suite.
TEST_TIMEOUT_S = 20.0


def guarded(
    seconds: float = TEST_TIMEOUT_S,
) -> Callable[[Callable[P, Awaitable[None]]], Callable[P, Awaitable[None]]]:
    """Run an async test under ``asyncio.wait_for``, so it can never hang."""

    def wrap(test: Callable[P, Awaitable[None]]) -> Callable[P, Awaitable[None]]:
        @functools.wraps(test)
        async def run(*args: P.args, **kwargs: P.kwargs) -> None:
            await asyncio.wait_for(test(*args, **kwargs), seconds)

        return run

    return wrap
