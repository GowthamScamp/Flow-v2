"""The configured MCP servers: started when first used, stopped when idle.

Light and fast: no server runs until one of its tools is called. The tools the
model can find come from the list kept when each server was added, so finding
a tool never starts a server either. A server idle for five minutes is
stopped; the next call starts it again.

The stop key reaches every server: ``kill_all`` is a stop hook (stop_all.py),
which ends each connection at once, failing the calls in flight.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from .catalog import CatalogEntry, Permission, decide, pin, qualified_name, split_name
from .http import Authorize, HttpTransport
from .inprocess import InProcessConnection, InProcessServer
from .protocol import CallResult, McpError, McpTool, SessionEnded
from .session import CALL_TIMEOUT_S, ClientSession, Connection
from .stdio import StdioTransport

logger = logging.getLogger(__name__)

TransportKind = Literal["stdio", "http", "builtin"]

#: A server unused for this long is stopped.
IDLE_S = 300.0
_REAP_EVERY_S = 30.0


@dataclass(frozen=True)
class PinnedTool:
    """A tool as it was when the user added (or last reviewed) its server."""

    tool: McpTool
    pinned: str
    permission: Permission = "ask"


@dataclass(frozen=True)
class ServerConfig:
    id: str
    name: str
    transport: TransportKind
    command: str = ""
    args: tuple[str, ...] = ()
    env: Mapping[str, str] = field(default_factory=dict)
    cwd: str | None = None
    url: str = ""
    enabled: bool = True
    #: Tools that send, post or delete may run (each still asks).
    sending: bool = False
    tools: tuple[PinnedTool, ...] = ()


def _reached_by(config: ServerConfig) -> tuple[object, ...]:
    """What a connection depends on: another server under the same id, added
    after this one was removed, is another connection."""

    return (
        config.transport,
        config.command,
        config.args,
        tuple(sorted(config.env.items())),
        config.cwd,
        config.url,
    )


class _Running:
    def __init__(self, connection: Connection, config: ServerConfig) -> None:
        self.connection = connection
        self.reached_by = _reached_by(config)
        self.last_used = time.monotonic()
        #: Tool name -> pin, as the server describes its tools now. None until
        #: it has said: then no tool can be told to be the one approved.
        self.current: dict[str, str] | None = None


class McpManager:
    def __init__(
        self,
        configs: Callable[[], Sequence[ServerConfig]],
        *,
        builtins: Mapping[str, Callable[[], InProcessServer]] | None = None,
        previewed: Collection[tuple[str, str]] = (),
        authorize: Callable[[ServerConfig], Authorize | None] | None = None,
        idle_s: float = IDLE_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._configs = configs
        self._builtins = dict(builtins or {})
        #: The built-in (server, tool) pairs that have a preview, known without
        #: starting a server: a call the user turns down starts nothing.
        self._previewed = frozenset(previewed)
        self._authorize = authorize
        self._idle_s = idle_s
        self._clock = clock
        self._running: dict[str, _Running] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._reaper: asyncio.Task[None] | None = None
        self._ending: set[asyncio.Task[None]] = set()

    # ---- what the model can find ------------------------------------------

    def servers(self) -> list[ServerConfig]:
        return [config for config in self._configs() if config.enabled]

    def server(self, server_id: str) -> ServerConfig | None:
        return next((c for c in self._configs() if c.id == server_id), None)

    def catalog(self) -> list[CatalogEntry]:
        """Every tool of every enabled server, as kept when it was added."""

        return [
            CatalogEntry(
                server_id=config.id,
                server_name=config.name,
                tool=item.tool,
                pinned=item.pinned,
                permission=item.permission,
            )
            for config in self.servers()
            for item in config.tools
        ]

    def entry(self, name: str) -> CatalogEntry | None:
        parts = split_name(name)
        if parts is None:
            return None
        return next(
            (entry for entry in self.catalog() if entry.name == name),
            None,
        )

    # ---- running servers --------------------------------------------------

    def is_running(self, server_id: str) -> bool:
        running = self._running.get(server_id)
        return running is not None and running.connection.alive

    async def discover(self, config: ServerConfig) -> list[McpTool]:
        """Connect to a server and list its tools, to add it or review it.

        The connection is kept, so a first call right after is quick.
        """

        running = await self._connect(config)
        tools = await running.connection.list_tools()
        running.current = {tool.name: pin(tool) for tool in tools}
        return tools

    async def call(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        timeout_s: float = CALL_TIMEOUT_S,
    ) -> CallResult:
        """Call ``<server>__<tool>``. The caller has decided it may run."""

        entry = self.entry(name)
        config = self.server(entry.server_id) if entry is not None else None
        if entry is None or config is None:
            raise McpError(f"There is no tool {name[:120]}.")
        try:
            return await self._call(config, entry, arguments, timeout_s)
        except SessionEnded:
            # The server restarted since the last call and did nothing with
            # this one: once more, on a new session.
            await self.stop(config.id)
            return await self._call(config, entry, arguments, timeout_s)

    async def _call(
        self,
        config: ServerConfig,
        entry: CatalogEntry,
        arguments: dict[str, Any],
        timeout_s: float,
    ) -> CallResult:
        running = await self._connect(config)
        running.last_used = self._clock()
        connection = running.connection
        if isinstance(connection, ClientSession):
            if running.current is None or connection.tools_changed:
                running.current = await _pins(connection)
            current = running.current.get(entry.tool.name)
            if current is None:
                raise McpError(f"{config.name} no longer offers {entry.tool.name}.")
            if current != entry.pinned:
                raise McpError(
                    f"{config.name} changed {entry.tool.name} since you added it. "
                    "Review the change in Settings → Apps & connectors first."
                )
        try:
            return await connection.call_tool(
                entry.tool.name, arguments, timeout_s=timeout_s
            )
        finally:
            running.last_used = self._clock()

    async def preview(self, name: str, arguments: dict[str, Any]) -> CallResult | None:
        """What a built-in app says the user must see before this call: who a
        mail goes to, say. None for every other server and tool."""

        entry = self.entry(name)
        config = self.server(entry.server_id) if entry is not None else None
        if entry is None or config is None or config.transport != "builtin":
            return None
        if (config.id, entry.tool.name) not in self._previewed:
            return None
        running = await self._connect(config)
        running.last_used = self._clock()
        connection = running.connection
        if not isinstance(connection, InProcessConnection):
            return None
        return await connection.preview(entry.tool.name, arguments)

    def check(self, name: str) -> tuple[str, str]:
        """``decide`` for a tool, with the server's Sending switch and, when the
        server is running, the tool's pin as the server now describes it."""

        entry = self.entry(name)
        config = self.server(entry.server_id) if entry is not None else None
        if entry is None or config is None:
            return "deny", f"There is no tool {name[:120]}."
        running = self._running.get(config.id)
        pins = running.current if running is not None else None
        current = pins.get(entry.tool.name) if pins is not None else None
        return decide(entry, sending=config.sending, current_pin=current)

    async def stop(self, server_id: str) -> None:
        running = self._running.pop(server_id, None)
        if running is not None:
            with contextlib.suppress(Exception):
                await running.connection.close()

    def kill_all(self) -> None:
        """The stop key: end every connection now, and clear up after it."""

        for running in list(self._running.values()):
            with contextlib.suppress(Exception):
                running.connection.kill()
            self._end_later(running.connection)
        self._running.clear()

    def _end_later(self, connection: Connection) -> None:
        """Release what a killed connection held (its job, pipes and sockets)."""

        async def end() -> None:
            with contextlib.suppress(Exception):
                await connection.close()

        with contextlib.suppress(RuntimeError):
            task = asyncio.get_running_loop().create_task(end())
            self._ending.add(task)
            task.add_done_callback(self._ending.discard)

    async def aclose(self) -> None:
        if self._reaper is not None:
            self._reaper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._reaper
            self._reaper = None
        for server_id in list(self._running):
            await self.stop(server_id)
        if self._ending:
            await asyncio.wait(set(self._ending), timeout=10)

    async def _connect(self, config: ServerConfig) -> _Running:
        lock = self._locks.setdefault(config.id, asyncio.Lock())
        async with lock:
            running = self._running.get(config.id)
            if (
                running is not None
                and running.connection.alive
                and running.reached_by == _reached_by(config)
            ):
                return running
            if running is not None:
                await self.stop(config.id)
            connection = self._open(config)
            try:
                await connection.open()
            except BaseException:
                with contextlib.suppress(Exception):
                    await connection.close()
                raise
            running = _Running(connection, config)
            self._running[config.id] = running
            self._start_reaper()
            if isinstance(connection, ClientSession):
                # The pins as the server describes its tools now, so a changed
                # description is caught before its first call. When it does not
                # say, a call asks again and is refused without an answer.
                with contextlib.suppress(McpError):
                    running.current = await _pins(connection)
            return running

    def _open(self, config: ServerConfig) -> Connection:
        if config.transport == "builtin":
            factory = self._builtins.get(config.id)
            if factory is None:
                raise McpError(f"{config.name} is not a server Flow has built in.")
            return InProcessConnection(factory())
        if config.transport == "stdio":
            if not config.command:
                raise McpError(f"{config.name} has no command to start.")
            return ClientSession(
                StdioTransport(
                    config.command,
                    config.args,
                    env=config.env,
                    cwd=config.cwd,
                    name=config.name,
                ),
                name=config.name,
            )
        authorize = self._authorize(config) if self._authorize is not None else None
        return ClientSession(
            HttpTransport(config.url, authorize=authorize, name=config.name),
            name=config.name,
        )

    def _start_reaper(self) -> None:
        if self._reaper is None or self._reaper.done():
            self._reaper = asyncio.create_task(self._reap())

    async def _reap(self) -> None:
        while self._running:
            await asyncio.sleep(_REAP_EVERY_S)
            now = self._clock()
            wanted = self._wanted()
            for server_id, running in list(self._running.items()):
                unwanted = wanted is not None and server_id not in wanted
                if unwanted or now - running.last_used >= self._idle_s:
                    logger.info(
                        "Stopping %s MCP server %s",
                        "unused" if unwanted else "idle",
                        server_id,
                    )
                    await self.stop(server_id)

    def _wanted(self) -> set[str] | None:
        """The servers that may run: one removed or turned off, or every one
        when apps are switched off, has no reason to stay. None: not known."""

        try:
            return {config.id for config in self.servers()}
        except Exception:
            logger.warning("Could not read the MCP servers", exc_info=True)
            return None


async def _pins(connection: ClientSession) -> dict[str, str]:
    return {tool.name: pin(tool) for tool in await connection.list_tools()}


def tool_names(manager: McpManager) -> list[str]:
    return [
        qualified_name(entry.server_id, entry.tool.name) for entry in manager.catalog()
    ]


__all__ = [
    "IDLE_S",
    "McpManager",
    "PinnedTool",
    "ServerConfig",
    "TransportKind",
    "tool_names",
]
