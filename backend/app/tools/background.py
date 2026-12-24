"""Commands that outlive the call that started them: a dev server, a long test run.

A command normally holds the agent until it ends, which a dev server never does. These
drain on their own while the agent works, and stop with the conversation, so nothing
keeps running after the person has left it. Each has its own copy of the sandbox: a
sandbox remembers its last command's exit code, and one finishing in the background
must not answer for the command the agent is waiting on.
"""

from __future__ import annotations

import asyncio
import copy
import logging
from dataclasses import dataclass, field

from ..sandbox.base import BoundedText, Sandbox

logger = logging.getLogger(__name__)

#: More than this and something has probably gone wrong; they all use the machine.
MAX_RUNNING = 3
#: The longest one may run: an hour, past which it is more likely forgotten than useful.
MAX_SECONDS = 3_600
#: What is kept of its output: the start and, mostly, the end.
_KEEP_CHARS = 20_000


@dataclass
class BackgroundCommand:
    id: str
    command: str
    output: BoundedText = field(default_factory=lambda: BoundedText(_KEEP_CHARS))
    exit_code: int | None = None
    timed_out: bool = False
    task: asyncio.Task[None] | None = None

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()


class BackgroundCommands:
    """One conversation's background commands."""

    def __init__(self) -> None:
        self._items: dict[str, BackgroundCommand] = {}
        self._made = 0

    def running(self) -> list[BackgroundCommand]:
        return [item for item in self._items.values() if item.running]

    def get(self, command_id: str) -> BackgroundCommand | None:
        return self._items.get(command_id)

    def known_ids(self) -> list[str]:
        return list(self._items)

    def start(
        self,
        sandbox: Sandbox,
        command: str,
        *,
        network: bool = False,
        timeout_s: int = MAX_SECONDS,
    ) -> BackgroundCommand | None:
        """Start it, or None if too many are running already."""

        if len(self.running()) >= MAX_RUNNING:
            return None
        self._made += 1
        item = BackgroundCommand(id=f"bg-{self._made}", command=command)
        item.task = asyncio.create_task(
            _drain(item, copy.copy(sandbox), network, timeout_s)
        )
        self._items[item.id] = item
        return item

    async def stop(self, command_id: str) -> bool:
        """End one. False if it had already ended, or was never started."""

        item = self._items.get(command_id)
        if item is None or item.task is None or item.task.done():
            return False
        item.task.cancel()
        await asyncio.gather(item.task, return_exceptions=True)
        return True

    async def stop_all(self) -> None:
        tasks = [item.task for item in self.running() if item.task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)


async def _drain(
    item: BackgroundCommand, sandbox: Sandbox, network: bool, timeout_s: int
) -> None:
    # Being cancelled lands inside the stream's own wait, and its cleanup ends the
    # process and whatever that started.
    try:
        async for chunk in sandbox.stream(
            item.command, timeout_s=timeout_s, network=network
        ):
            if chunk.stream in {"stdout", "stderr"}:
                item.output.append(chunk.text)
    except Exception as exc:
        # Nobody awaits this task: said in the output, where command_status shows
        # it, or the command would look stopped for no reason.
        logger.info("A background command could not be run", exc_info=True)
        item.output.append(f"\n[it could not be run: {exc}]")
        return
    result = sandbox.result_from_stream("", "")
    item.exit_code, item.timed_out = result.exit_code, result.timed_out


__all__ = ["MAX_RUNNING", "MAX_SECONDS", "BackgroundCommand", "BackgroundCommands"]
