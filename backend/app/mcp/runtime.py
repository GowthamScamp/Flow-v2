"""The MCP manager for this Flow process, built from the servers in settings.

One manager serves every conversation: a server one chat started is reused by
the next. The server list is read from settings (v17) and kept for a few
seconds, so finding tools does not read the database for every call. The
MCP switch in Settings → Apps turns every server off at once. The stop key
ends every connection (stop_all.register_stop_hook).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from .catalog import Permission
from .http import Authorize
from .inprocess import InProcessServer
from .manager import McpManager, PinnedTool, ServerConfig
from .oauth import OAuthClient
from .protocol import McpTool, ToolHints

if TYPE_CHECKING:
    from ..settings.models import McpServerRecord
    from ..settings.secrets import SecretStore
    from ..settings.service import SettingsService

#: How long the server list read from settings is reused.
CONFIG_TTL_S = 5.0

_MANAGER: McpManager | None = None
_CONFIGS: _Configs | None = None
_UNHOOK: Callable[[], None] | None = None


def server_config(record: McpServerRecord, secrets: SecretStore) -> ServerConfig:
    """A settings row as the manager runs it, its secret values filled in."""

    secret = {
        name: value
        for name, reference in record.secret_env.items()
        if (value := secrets.get(reference)) is not None
    }
    tools = []
    for tool in record.tools:
        permission: Permission = tool.permission
        tools.append(
            PinnedTool(
                tool=McpTool(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.input_schema,
                    title=tool.title,
                    hints=ToolHints(
                        read_only=tool.read_only,
                        destructive=tool.destructive,
                        idempotent=tool.idempotent,
                        open_world=tool.open_world,
                    ),
                ),
                pinned=tool.pin,
                permission=permission,
            )
        )
    return ServerConfig(
        id=record.id,
        name=record.name,
        transport=record.transport,
        command=record.command,
        args=tuple(record.args),
        env={**record.env, **secret},
        secrets=tuple(secret.values()),
        cwd=record.cwd,
        url=record.url,
        enabled=record.enabled,
        sending=record.sending,
        tools=tuple(tools),
    )


class _Configs:
    """The servers in settings, read at most every ``CONFIG_TTL_S``."""

    def __init__(self, service: SettingsService) -> None:
        self._service = service
        self._read_at = float("-inf")
        self._configs: list[ServerConfig] = []

    def __call__(self) -> list[ServerConfig]:
        now = time.monotonic()
        if now - self._read_at < CONFIG_TTL_S:
            return self._configs
        self._read_at = now
        if not self._service.get_settings().apps.mcp:
            self._configs = []
            return self._configs
        self._configs = [
            server_config(record, self._service.secrets)
            for record in self._service.store.list_mcp_servers()
        ]
        return self._configs

    def forget(self) -> None:
        self._read_at = float("-inf")


def oauth_reference(server_id: str, secrets: SecretStore) -> str:
    """Where a remote server's sign-in is kept, under a name of the server's
    own: the system's credential store when there is one, so it outlives this
    Flow process, else this process's memory. Either way the name is one the
    store keeps values under, so every part of Flow finds the same tokens."""

    kind = "keyring" if secrets.durable else "memory"
    return f"{kind}:mcp-oauth-{server_id}"


def _authorizer(service: SettingsService) -> Callable[[ServerConfig], Authorize | None]:
    # One sign-in client per server, kept while the server's address and
    # client id stay the same: its lock lets one sign-in run at a time, however
    # many connections ask, and it remembers where the store kept the tokens.
    clients: dict[str, tuple[tuple[str, str | None], OAuthClient]] = {}

    def authorize(config: ServerConfig) -> Authorize | None:
        if config.transport != "http":
            return None
        record = next(
            (r for r in service.store.list_mcp_servers() if r.id == config.id), None
        )
        client_id = record.client_id if record is not None else None
        held = clients.get(config.id)
        if held is None or held[0] != (config.url, client_id):
            client = OAuthClient(
                config.url,
                secrets_store=service.secrets,
                reference=oauth_reference(config.id, service.secrets),
                client_id=client_id,
            )
            held = ((config.url, client_id), client)
            clients[config.id] = held
        return held[1].token

    return authorize


def get_mcp_manager(
    service: SettingsService,
    *,
    builtins: Mapping[str, Callable[[], InProcessServer]] | None = None,
) -> McpManager:
    """The process's manager, made on first use. Nothing starts until a tool
    is called."""

    global _MANAGER, _CONFIGS, _UNHOOK
    if _MANAGER is None:
        from ..connectors import PREVIEWED
        from ..stop_all import register_stop_hook

        _CONFIGS = _Configs(service)
        _MANAGER = McpManager(
            _CONFIGS,
            builtins=builtins,
            previewed=PREVIEWED,
            authorize=_authorizer(service),
        )
        _UNHOOK = register_stop_hook(_MANAGER.kill_all, name="mcp")
    return _MANAGER


async def server_changed(server_id: str, *, stop: bool = False) -> None:
    """Use what Settings now says of a server from the next call on, rather
    than when the kept list is next read: a tool just set to Block must not run
    a few seconds more. ``stop`` also ends its connection, for a server that
    was removed, turned off, or signed in to again."""

    if _CONFIGS is not None:
        _CONFIGS.forget()
    if stop and _MANAGER is not None:
        await _MANAGER.stop(server_id)


async def shutdown_mcp() -> None:
    """Stop every server, for the server's own shutdown."""

    global _MANAGER, _CONFIGS, _UNHOOK
    manager, _MANAGER, _CONFIGS = _MANAGER, None, None
    if _UNHOOK is not None:
        _UNHOOK()
        _UNHOOK = None
    if manager is not None:
        await manager.aclose()


__all__ = [
    "CONFIG_TTL_S",
    "get_mcp_manager",
    "oauth_reference",
    "server_changed",
    "server_config",
    "shutdown_mcp",
]
