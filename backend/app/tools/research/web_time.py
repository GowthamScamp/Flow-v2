"""Chat's limit on time spent on the web, applied around web_search and
fetch_page (``ToolContext.web_budget``; research has its own deadlines).

A call made after the time is up does not run: it answers that time is up,
as a success, so the model reads it as an instruction to answer rather than
an error to retry. A call still running when the time runs out is cut off.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable

from ..base import ToolContext, ToolResult


def time_up(seconds: float) -> str:
    return (
        f"Search time ({seconds:g} s) is up for this reply. Answer now from what "
        "you have found, and say what you could not check."
    )


async def within_web_budget(
    ctx: ToolContext, work: Callable[[], Awaitable[ToolResult]]
) -> ToolResult:
    budget = ctx.web_budget
    if budget is None:
        return await work()
    budget.start()
    if budget.spent:
        return ToolResult.success(time_up(budget.seconds))
    deadline = asyncio.timeout(budget.remaining())
    try:
        async with deadline:
            return await work()
    except TimeoutError:
        if not deadline.expired():
            raise
        return ToolResult.failure(
            f"stopped at the {budget.seconds:g}-second search limit. Answer from "
            "what you have found."
        )
