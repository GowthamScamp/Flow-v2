"""MCP servers that run inside Flow: the built-in connectors.

Outlook, Teams, Slack and Gmail are written as MCP servers, so they are found,
pinned, permitted and called exactly like a server the user adds. They run in
Flow's own process: no subprocess, no port, nothing to start. An
``InProcessServer`` declares its tools and handles calls; ``InProcessConnection``
gives it the same face as a session over a transport.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .protocol import (
    CallResult,
    McpClosed,
    McpError,
    McpTimeout,
    McpTool,
    TextContent,
    ToolHints,
)
from .session import CALL_TIMEOUT_S

Handler = Callable[[dict[str, Any]], Awaitable[CallResult]]


@dataclass(frozen=True)
class ServerTool:
    """One tool of a built-in server, and the function that answers it."""

    tool: McpTool
    handler: Handler
    #: What the user must see before they allow the call, when its arguments do
    #: not say it (an id is not who a mail goes to). An error result refuses it.
    preview: Handler | None = None


def text_result(text: str, *, is_error: bool = False) -> CallResult:
    return CallResult(content=(TextContent(text),), is_error=is_error)


def tool(
    name: str,
    description: str,
    properties: dict[str, Any],
    *,
    required: Sequence[str] = (),
    read_only: bool = True,
    destructive: bool = False,
    title: str = "",
) -> Callable[[Handler], ServerTool]:
    """Declare one tool of a built-in server, with its schema and hints."""

    def wrap(handler: Handler) -> ServerTool:
        return ServerTool(
            McpTool(
                name=name,
                description=description,
                input_schema={
                    "type": "object",
                    "properties": properties,
                    "required": list(required),
                    "additionalProperties": False,
                },
                title=title,
                hints=ToolHints(
                    read_only=read_only,
                    destructive=destructive,
                    idempotent=read_only,
                    open_world=True,
                ),
            ),
            handler,
        )

    return wrap


@dataclass
class InProcessServer:
    """A server's name, what it tells the model, and its tools."""

    name: str
    instructions: str = ""
    tools: list[ServerTool] = field(default_factory=list)

    def find(self, name: str) -> ServerTool | None:
        return next((item for item in self.tools if item.tool.name == name), None)


class InProcessConnection:
    def __init__(self, server: InProcessServer) -> None:
        self._server = server
        self._open = False
        self._calls: set[asyncio.Task[CallResult]] = set()

    @property
    def alive(self) -> bool:
        return self._open

    @property
    def instructions(self) -> str:
        return self._server.instructions

    async def open(self) -> None:
        self._open = True

    async def list_tools(self) -> list[McpTool]:
        return [item.tool for item in self._server.tools]

    async def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout_s: float = CALL_TIMEOUT_S
    ) -> CallResult:
        if not self._open:
            raise McpClosed(f"{self._server.name} is not running.")
        found = self._server.find(name)
        if found is None:
            raise McpError(f"{self._server.name} has no tool {name[:80]}.")
        return await self._run(found.handler, name, arguments, timeout_s)

    async def preview(
        self, name: str, arguments: dict[str, Any], *, timeout_s: float = CALL_TIMEOUT_S
    ) -> CallResult | None:
        """What to show the user before this call, or None when its arguments
        say it all."""

        found = self._server.find(name)
        if not self._open or found is None or found.preview is None:
            return None
        return await self._run(found.preview, name, arguments, timeout_s)

    async def _run(
        self, handler: Handler, name: str, arguments: dict[str, Any], timeout_s: float
    ) -> CallResult:
        task = asyncio.ensure_future(handler(arguments))
        self._calls.add(task)
        try:
            async with asyncio.timeout(timeout_s):
                return await task
        except TimeoutError:
            task.cancel()
            raise McpTimeout(f"{name} did not finish in {timeout_s:g} s.") from None
        except asyncio.CancelledError:
            # ``kill`` cancelled the handler, not the caller: the call fails, as
            # a session's does, rather than looking to the caller as if it had
            # been stopped itself.
            current = asyncio.current_task()
            if task.cancelled() and (current is None or not current.cancelling()):
                raise McpClosed(f"{self._server.name} was stopped.") from None
            raise
        finally:
            self._calls.discard(task)

    async def close(self) -> None:
        self.kill()

    def kill(self) -> None:
        self._open = False
        for task in list(self._calls):
            task.cancel()


__all__ = [
    "Handler",
    "InProcessConnection",
    "InProcessServer",
    "ServerTool",
    "text_result",
    "tool",
]
