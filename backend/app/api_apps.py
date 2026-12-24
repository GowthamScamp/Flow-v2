"""Settings for Work's apps (3.0): kept grants, the blocklist, and MCP servers.

Under ``/api/v1/apps``:

- ``access/grants``: the folders and apps the user chose to keep allowing, and
  revoking one;
- ``access/blocklist``: the apps Flow never touches or always asks about, each
  with its reason (access/blocklist.py), read-only;
- ``mcp/servers``: the servers the user added, each tool's Always / Ask /
  Block, the Sending switch, and the review a server needs when its tools
  change (mcp/catalog.py);
- ``skills``: the installed skills and the ones that could not be read
  (skills/library.py), read-only.

The ``apps`` settings section (computer use, cloud screenshots, the browser,
MCP) and the stop key travel with the other settings (``/api/v1/settings``).

Light: ``app.mcp`` and ``app.access.blocklist`` load on the first request that
needs them, never when the server starts (tests/test_light_startup.py).

Secrets a server's environment needs go to the settings secret store; its
record keeps only references, and no response carries either. Adding a server
starts nothing: the response gives the exact command line, and only checking
the server's tools, which the user does after reading it, runs it. Checking
uses a connection of its own that is always closed; the running app's servers
come from the saved records (mcp/runtime.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, TypeVar
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi import Path as ApiPath
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .api_v1 import _http_error, _record_audit
from .audit import redact_sensitive
from .auth import require_http_auth
from .services import get_settings_service
from .settings import (
    SecretStore,
    SecretStoreError,
    SettingsConflictError,
    SettingsNotFoundError,
    SettingsService,
)
from .settings.models import (
    AccessGrantRecord,
    McpServerRecord,
    McpToolRecord,
    utc_now,
)
from .settings.store import MAX_MCP_SERVERS

if TYPE_CHECKING:
    from .connectors import ConnectorInfo
    from .mcp.oauth import OAuthClient
    from .mcp.protocol import McpTool

router = APIRouter(prefix="/api/v1/apps", dependencies=[Depends(require_http_auth)])
_log = logging.getLogger(__name__)

McpPermission = Literal["always", "ask", "block"]
McpDecision = Literal["allow", "ask", "deny"]

_SERVER_ID = r"^[a-z0-9][a-z0-9_-]{0,23}$"
_GRANT_ID = r"^[A-Za-z0-9._-]{1,64}$"
_PIN = r"^[0-9a-f]{64}$"
_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
#: An environment name that holds a credential, as sandbox/process.py strips
#: them: such a value belongs in the secret store, not in the plain record.
_SECRET_NAME = re.compile(
    r"(?:^|_)(?:key|api_?key|access_?key|private_?key|token|pat|secret|password"
    r"|passwd|passphrase|credentials?|auth|cookie)(?:_|$)",
    re.IGNORECASE,
)
#: Ids kept for the connectors Flow will build in (PLAN §5), so a server added
#: now never takes the name one of them needs.
RESERVED_IDS = frozenset({"outlook", "teams", "slack", "gmail"})
#: Connecting to a server and listing its tools may take this long in all.
DISCOVER_TIMEOUT_S = 30.0
#: The same for a server Flow starts: the first run of one through ``npx`` or
#: ``uvx`` downloads it.
START_TIMEOUT_S = 90.0
#: How much of each of a failed server's last lines its message holds.
_LAST_LINE_CHARS = 150

ServerId = Annotated[str, ApiPath(pattern=_SERVER_ID)]
GrantId = Annotated[str, ApiPath(pattern=_GRANT_ID)]


class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Request(BaseModel):
    # Not StrictRequest: stripping spaces would change a command's arguments.
    model_config = ConfigDict(extra="forbid")


# ---- access ------------------------------------------------------------------


class AccessGrantList(_Response):
    grants: list[AccessGrantRecord]


class BlockedAppKind(_Response):
    """One row of the built-in blocklist."""

    kind: str
    #: ``refuse``: Flow never looks at or controls it. ``ask``: every step asks.
    level: Literal["refuse", "ask"]
    reason: str
    #: Executables, without ``.exe``; a trailing ``*`` matches every name that
    #: starts so.
    names: list[str]
    #: The starts of packaged apps' AppUserModelIDs.
    packages: list[str]


class Blocklist(_Response):
    rules: list[BlockedAppKind]
    #: Refused whatever the app: one run as administrator, or one Flow cannot name.
    always_refused: list[str]


@router.get("/access/grants", response_model=AccessGrantList)
async def list_access_grants() -> AccessGrantList:
    service = get_settings_service()
    try:
        grants = await asyncio.to_thread(service.store.list_access_grants)
    except Exception as exc:
        raise _http_error(exc) from exc
    return AccessGrantList(grants=grants)


@router.delete("/access/grants/{grant_id}", status_code=204)
async def revoke_access_grant(grant_id: GrantId) -> Response:
    """Revoke a kept grant. The next step that needs it asks again."""

    service = get_settings_service()
    try:
        grants = await asyncio.to_thread(service.store.list_access_grants)
        grant = next((item for item in grants if item.id == grant_id), None)
        deleted = await asyncio.to_thread(service.store.delete_access_grant, grant_id)
    except Exception as exc:
        raise _http_error(exc) from exc
    if not deleted:
        raise _http_error(
            SettingsNotFoundError(f"access grant '{grant_id}' was not found")
        )
    await _record_audit(
        "access_grant_revoked",
        kind=grant.kind if grant else None,
        name=(grant.display_name or grant.target) if grant else None,
    )
    return Response(status_code=204)


@router.get("/access/blocklist", response_model=Blocklist)
async def access_blocklist() -> Blocklist:
    # Loaded here, not at import: access/apps.py binds Windows APIs.
    from .access.blocklist import APP_RULES, ELEVATED_REASON, UNKNOWN_APP_REASON

    return Blocklist(
        rules=[
            BlockedAppKind(
                kind=rule.kind,
                level=rule.level,
                reason=rule.reason,
                names=list(rule.exe_names),
                packages=list(rule.aumid_prefixes),
            )
            for rule in APP_RULES
        ],
        always_refused=[ELEVATED_REASON, UNKNOWN_APP_REASON],
    )


# ---- MCP servers: shapes -----------------------------------------------------


class McpToolView(_Response):
    """A kept tool, as approved, and what a call to it does now."""

    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool
    destructive: bool
    idempotent: bool
    open_world: bool
    pin: str
    permission: McpPermission
    #: It sends, posts, changes or deletes something outside Flow.
    acts_outward: bool
    #: What a call does with the server's switches as they are: run, ask, refuse.
    decision: McpDecision
    decision_reason: str


class McpServerView(_Response):
    id: str
    name: str
    transport: Literal["stdio", "http", "builtin"]
    command: str
    args: list[str]
    env: dict[str, str]
    #: The names of its secret environment values; the values stay in the
    #: secret store and never leave it through this API.
    secret_env_names: list[str]
    cwd: str | None
    url: str
    client_id: str | None
    enabled: bool
    sending: bool
    tools: list[McpToolView]
    #: The exact command line Flow runs, for a server it starts; else empty.
    command_line: str
    #: A check since Flow started found tools unlike the kept ones.
    review_needed: bool
    #: When its tools were last checked since Flow started, or None.
    checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class McpServerList(_Response):
    servers: list[McpServerView]


EnvValue = Annotated[str, Field(max_length=4_096)]
ArgValue = Annotated[str, Field(max_length=4_096)]


class McpServerCreate(_Request):
    """A server to add: a command Flow runs (stdio) or a URL (http)."""

    #: Made from the name when left out.
    id: str | None = Field(default=None, pattern=_SERVER_ID)
    name: str = Field(min_length=1, max_length=80)
    transport: Literal["stdio", "http"]
    command: str = Field(default="", max_length=1_024)
    args: list[ArgValue] = Field(default_factory=list, max_length=64)
    #: Environment values that are not secret.
    env: dict[str, EnvValue] = Field(default_factory=dict, max_length=64)
    #: Environment values that are: kept in the secret store.
    secret_env: dict[str, SecretStr] = Field(default_factory=dict, max_length=64)
    cwd: str | None = Field(default=None, max_length=4_096)
    url: str = Field(default="", max_length=2_048)
    client_id: str | None = Field(default=None, max_length=256)


class McpServerUpdate(_Request):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    enabled: bool | None = None
    sending: bool | None = None
    #: Tool name -> Always / Ask / Block, for the tools named.
    permissions: dict[str, McpPermission] | None = Field(default=None, max_length=500)


class McpDiscoveredTool(_Response):
    """A tool as the server describes it now, beside the kept one."""

    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool
    destructive: bool
    idempotent: bool
    open_world: bool
    pin: str
    acts_outward: bool
    default_permission: McpPermission
    #: What it will be once the list is accepted: kept for an unchanged tool,
    #: the default for a new one, and Ask (or Block) for a changed one.
    permission: McpPermission
    change: Literal["new", "changed", "unchanged"]
    #: The kept description and title of a changed tool, to show beside the new.
    previous_description: str | None = None
    previous_title: str | None = None


class McpRemovedTool(_Response):
    name: str
    title: str
    description: str


class McpDiscovery(_Response):
    """What a server offers now. ``ok`` is false when it could not be reached."""

    ok: bool
    message: str
    #: The server answered that the user must sign in first.
    sign_in_required: bool = False
    #: What the server calls itself.
    server_name: str = ""
    tools: list[McpDiscoveredTool] = Field(default_factory=list)
    removed: list[McpRemovedTool] = Field(default_factory=list)
    #: Accepting would change the kept tools: a review is needed.
    changed: bool = False
    #: Tool name -> pin, to send back to ``review`` as what the user saw.
    pins: dict[str, str] = Field(default_factory=dict)


class McpSignIn(_Response):
    """How signing in to a remote server went. No token is ever returned."""

    ok: bool
    message: str


class McpReviewAccept(_Request):
    """Accept the tools the user was shown, by their pins."""

    pins: dict[str, Annotated[str, Field(pattern=_PIN)]] = Field(max_length=500)
    #: Permissions to set at the same time, for tools in ``pins``.
    permissions: dict[str, McpPermission] = Field(default_factory=dict, max_length=500)


# ---- MCP servers: what this process remembers --------------------------------


@dataclass(frozen=True)
class _Discovery:
    tools: tuple[McpTool, ...]
    pins: dict[str, str]
    server_name: str
    checked_at: datetime


#: The last check of each server since Flow started. ``review`` accepts only
#: the list a check found, so what is kept is what the user was shown.
_DISCOVERIES: dict[str, _Discovery] = {}
_LOCKS: dict[str, asyncio.Lock] = {}


def forget_discoveries() -> None:
    """Drop what this process remembers of checks (tests, a new data folder)."""

    _DISCOVERIES.clear()
    _LOCKS.clear()


def http_client() -> httpx.AsyncClient | None:
    """The client a remote server is reached with; None lets the transport make
    its own. Tests put one over ``httpx.MockTransport`` here."""

    return None


def open_sign_in_page(url: str) -> object:
    """Open a server's sign-in page in the user's own browser, where they
    sign in themselves. Tests replace it."""

    import webbrowser

    return webbrowser.open(url)


def _oauth_client(
    record: McpServerRecord, secrets: SecretStore, client: httpx.AsyncClient | None
) -> OAuthClient:
    from .mcp.oauth import OAuthClient as _OAuthClient
    from .mcp.runtime import oauth_reference

    return _OAuthClient(
        record.url,
        secrets_store=secrets,
        reference=oauth_reference(record.id, secrets),
        client_id=record.client_id,
        open_browser=open_sign_in_page,
        http=client,
    )


def _lock(server_id: str) -> asyncio.Lock:
    return _LOCKS.setdefault(server_id, asyncio.Lock())


def _conflict(message: str) -> HTTPException:
    return _http_error(SettingsConflictError(message))


def command_line(record: McpServerRecord) -> str:
    """The command line Flow runs for a stdio server, as the OS receives it."""

    if record.transport != "stdio":
        return ""
    parts = [record.command, *record.args]
    if sys.platform == "win32":
        return subprocess.list2cmdline(parts)
    return shlex.join(parts)


def _mcp_tool(tool: McpToolRecord) -> McpTool:
    from .mcp.protocol import McpTool, ToolHints

    return McpTool(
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
    )


def _tool_view(record: McpServerRecord, tool: McpToolRecord) -> McpToolView:
    from .mcp.catalog import CatalogEntry, acts_outward, decide

    mcp_tool = _mcp_tool(tool)
    outward = acts_outward(mcp_tool)
    decision: McpDecision
    if not record.enabled:
        decision, reason = "deny", f"{record.name} is turned off."
    else:
        decision, reason = decide(
            CatalogEntry(
                server_id=record.id,
                server_name=record.name,
                tool=mcp_tool,
                pinned=tool.pin,
                permission=tool.permission,
            ),
            sending=record.sending,
        )
    if decision == "ask":
        reason = (
            "It sends or changes something, so Flow asks each time, even set to Always."
            if outward and tool.permission == "always"
            else "Flow asks before each use."
        )
    elif decision == "allow":
        reason = "Runs without asking."
    return McpToolView(
        name=tool.name,
        title=tool.title,
        description=tool.description,
        input_schema=tool.input_schema,
        read_only=tool.read_only,
        destructive=tool.destructive,
        idempotent=tool.idempotent,
        open_world=tool.open_world,
        pin=tool.pin,
        permission=tool.permission,
        acts_outward=outward,
        decision=decision,
        decision_reason=reason,
    )


def _server_view(record: McpServerRecord) -> McpServerView:
    discovery = _DISCOVERIES.get(record.id)
    kept = {tool.name: tool.pin for tool in record.tools}
    return McpServerView(
        id=record.id,
        name=record.name,
        transport=record.transport,
        command=record.command,
        args=list(record.args),
        env=dict(record.env),
        secret_env_names=sorted(record.secret_env),
        cwd=record.cwd,
        url=record.url,
        client_id=record.client_id,
        enabled=record.enabled,
        sending=record.sending,
        tools=[_tool_view(record, tool) for tool in record.tools],
        command_line=command_line(record),
        review_needed=discovery is not None and discovery.pins != kept,
        checked_at=discovery.checked_at if discovery else None,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _server_record(service: SettingsService, server_id: str) -> McpServerRecord:
    for record in service.store.list_mcp_servers():
        if record.id == server_id:
            return record
    raise SettingsNotFoundError(f"MCP server '{server_id}' was not found")


# ---- MCP servers: adding one -------------------------------------------------


def _resolve_command(command: str) -> str:
    """The program a command names, as an absolute path, so the command line
    the user confirms is the one that runs whatever PATH says later."""

    if not command:
        raise ValueError("A server Flow runs needs a command.")
    if "\x00" in command:
        raise ValueError("The command must not contain a NUL character.")
    if os.path.dirname(command):
        path = os.path.abspath(os.path.expanduser(command))
        if not os.path.isfile(path):
            raise ValueError(f"There is no program at {command}.")
        return path
    found = shutil.which(command)
    if found is None:
        raise ValueError(
            f"Flow could not find {command} on this computer. "
            "Give its full path, or install it first."
        )
    return os.path.abspath(found)


def _check_env(env: dict[str, str], secret_names: set[str]) -> None:
    for name, value in env.items():
        if not _ENV_NAME.fullmatch(name):
            raise ValueError(f"{name[:60]!r} is not an environment variable name.")
        if "\x00" in value:
            raise ValueError(f"{name} must not contain a NUL character.")
        if _SECRET_NAME.search(name):
            raise ValueError(
                f"{name} looks like a secret. Add it as a secret value, which "
                "Flow keeps in this computer's credential store."
            )
    for name in secret_names:
        if not _ENV_NAME.fullmatch(name):
            raise ValueError(f"{name[:60]!r} is not an environment variable name.")
        if name in env:
            raise ValueError(f"{name} is given both as a value and as a secret.")


def _free_id(wanted: str, taken: set[str]) -> str:
    if wanted not in taken and wanted not in RESERVED_IDS:
        return wanted
    for number in range(2, MAX_MCP_SERVERS + 2):
        suffix = f"-{number}"
        candidate = f"{wanted[: 24 - len(suffix)]}{suffix}"
        if candidate not in taken and candidate not in RESERVED_IDS:
            return candidate
    raise SettingsConflictError("there is no free id for this server")


def _slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", name.lower()).strip("-_")[:24].strip("-_")
    return slug or "server"


def _add_server(service: SettingsService, request: McpServerCreate) -> McpServerRecord:
    """Validate, keep the secrets, save the record. Runs nothing."""

    name = request.name.strip()
    if not name:
        raise ValueError("A server needs a name.")
    secret_names = set(request.secret_env)
    if request.transport == "stdio":
        if request.url or request.client_id:
            raise ValueError("A server Flow runs has a command, not a URL.")
        command = _resolve_command(request.command.strip())
        _check_env(request.env, secret_names)
        cwd = request.cwd.strip() if request.cwd else None
        if cwd is not None and not (os.path.isabs(cwd) and os.path.isdir(cwd)):
            raise ValueError(f"{cwd} is not a folder on this computer.")
        url = ""
    else:
        if request.command or request.args or request.env or request.secret_env:
            raise ValueError("A remote server has a URL, not a command.")
        if request.cwd:
            raise ValueError("A remote server has no working folder.")
        command, cwd = "", None
        url = request.url.strip()
        parts = urlsplit(url)
        if parts.username or parts.password:
            raise ValueError(
                "Leave sign-in details out of the URL; the server asks for them."
            )
    servers = service.store.list_mcp_servers()
    if len(servers) >= MAX_MCP_SERVERS:
        raise SettingsConflictError(f"at most {MAX_MCP_SERVERS} servers can be added")
    taken = {server.id for server in servers}
    if request.id is not None:
        if request.id in taken or request.id in RESERVED_IDS:
            raise SettingsConflictError(f"the id '{request.id}' is already in use")
        server_id = request.id
    else:
        server_id = _free_id(_slug(name), taken)

    references: dict[str, str] = {}
    try:
        for secret_name, value in request.secret_env.items():
            references[secret_name] = service.secrets.put(value.get_secret_value())
        record = McpServerRecord(
            id=server_id,
            name=name,
            transport=request.transport,
            command=command,
            args=list(request.args),
            env=dict(request.env),
            secret_env=references,
            cwd=cwd,
            url=url,
            client_id=(request.client_id or "").strip() or None,
        )
        return service.store.save_mcp_server(record)
    except Exception:
        for reference in references.values():
            with contextlib.suppress(Exception):
                service.secrets.delete(reference)
        raise


# ---- MCP servers: checking one -----------------------------------------------


class _Unreachable(Exception):
    """The server could not be checked, for a reason the user can act on.
    ``said`` is what it last wrote to its error output."""

    def __init__(self, message: str, said: list[str] | None = None) -> None:
        super().__init__(message)
        self.said = said or []


def _secret_env(record: McpServerRecord, secrets: SecretStore) -> dict[str, str]:
    """The secret environment values a stdio server is started with."""

    values: dict[str, str] = {}
    for name, reference in record.secret_env.items():
        value = secrets.get(reference)
        if not value:
            raise _Unreachable(
                f"The secret value {name} is no longer in this computer's "
                "credential store. Remove the server and add it again."
            )
        values[name] = value
    return values


def _remote_client() -> httpx.AsyncClient:
    return http_client() or httpx.AsyncClient(
        timeout=httpx.Timeout(60.0, connect=15.0), follow_redirects=False
    )


async def _list_tools(
    record: McpServerRecord, secret_env: dict[str, str], secrets: SecretStore
) -> tuple[list[McpTool], str]:
    """Connect, list the tools, and always close. Returns the tools and what
    the server calls itself.

    A remote server is reached with the user's sign-in when one is kept. It
    never starts a sign-in: a server that still answers 401 is reported as
    needing one, and the user signs in with ``sign_in_mcp_server``.
    """

    from .mcp.http import HttpTransport
    from .mcp.protocol import McpError
    from .mcp.session import ClientSession, Transport
    from .mcp.stdio import StdioTransport

    limit = START_TIMEOUT_S if record.transport == "stdio" else DISCOVER_TIMEOUT_S
    client: httpx.AsyncClient | None = None
    transport: Transport
    if record.transport == "stdio":
        transport = StdioTransport(
            record.command,
            record.args,
            env={**record.env, **secret_env},
            cwd=record.cwd,
            name=record.name,
        )
    elif record.transport == "http":
        client = _remote_client()
        oauth = _oauth_client(record, secrets, client)

        async def kept_only(challenge: str | None) -> str | None:
            return None if challenge is not None else await oauth.token(None)

        transport = HttpTransport(
            record.url, client=client, authorize=kept_only, name=record.name
        )
    else:
        raise _Unreachable(
            f"{record.name} is built into Flow; there is nothing to check."
        )
    session = ClientSession(transport, name=record.name, request_timeout_s=limit)
    try:
        async with asyncio.timeout(limit):
            await session.open()
            tools = await session.list_tools()
        return tools, session.server_name
    except (McpError, TimeoutError) as exc:
        said: list[str] = []
        if isinstance(transport, StdioTransport):
            # Asked before it is closed, which ends its error output.
            said = await transport.last_words()
        elif isinstance(exc, McpError):
            raise
        late = f"{record.name} did not answer in {limit:g} s."
        message = late if isinstance(exc, TimeoutError) else str(exc)
        raise _Unreachable(message, said) from None
    finally:
        try:
            await asyncio.wait_for(session.close(), 10)
        except Exception:
            with contextlib.suppress(Exception):
                session.kill()
        if client is not None:
            with contextlib.suppress(Exception):
                await client.aclose()


def _clean(message: str, secret_values: list[str]) -> str:
    """A failure's message for the user: no secret value, nothing secret-shaped."""

    for value in secret_values:
        message = message.replace(value, "[secret]")
    return str(redact_sensitive(message))[:500]


def _why_unreachable(exc: Exception, secret_values: list[str]) -> str:
    """What went wrong, and what the server itself last said of it: a server
    that needs a key prints so, and ends."""

    message = _clean(str(exc), secret_values)
    said = exc.said if isinstance(exc, _Unreachable) else []
    lines = [_clean(line, secret_values)[:_LAST_LINE_CHARS] for line in said]
    if not lines:
        return message
    return "\n".join([f"{message} It last said:", *lines])


def _accepted_permission(
    previous: McpToolRecord | None, pin: str, default: McpPermission
) -> McpPermission:
    if previous is None:
        return default
    if previous.pin == pin:
        return previous.permission
    # Changed since it was approved: Block carries over; anything looser starts
    # again from the default, since the description the user approved is gone.
    return "block" if previous.permission == "block" else default


def _discovery_view(record: McpServerRecord, discovery: _Discovery) -> McpDiscovery:
    from .mcp.catalog import acts_outward, default_permission

    kept = {tool.name: tool for tool in record.tools}
    tools: list[McpDiscoveredTool] = []
    for tool in discovery.tools:
        pin = discovery.pins[tool.name]
        previous = kept.get(tool.name)
        change: Literal["new", "changed", "unchanged"] = (
            "new"
            if previous is None
            else ("unchanged" if previous.pin == pin else "changed")
        )
        default = default_permission(tool)
        tools.append(
            McpDiscoveredTool(
                name=tool.name,
                title=tool.title,
                description=tool.description,
                input_schema=tool.input_schema,
                read_only=tool.hints.read_only,
                destructive=tool.hints.destructive,
                idempotent=tool.hints.idempotent,
                open_world=tool.hints.open_world,
                pin=pin,
                acts_outward=acts_outward(tool),
                default_permission=default,
                permission=_accepted_permission(previous, pin, default),
                change=change,
                previous_description=(
                    previous.description if previous and change == "changed" else None
                ),
                previous_title=(
                    previous.title if previous and change == "changed" else None
                ),
            )
        )
    removed = [
        McpRemovedTool(name=tool.name, title=tool.title, description=tool.description)
        for name, tool in kept.items()
        if name not in discovery.pins
    ]
    changed = discovery.pins != {tool.name: tool.pin for tool in record.tools}
    count = len(tools)
    if not record.tools:
        message = f"{record.name} offers {count} tool{'s' if count != 1 else ''}."
    elif changed:
        message = f"{record.name} changed its tools since you added it. Review them."
    else:
        message = f"{record.name}'s tools are as you approved them."
    return McpDiscovery(
        ok=True,
        message=message,
        server_name=discovery.server_name,
        tools=tools,
        removed=removed,
        changed=changed,
        pins=dict(discovery.pins),
    )


# ---- MCP servers: routes -----------------------------------------------------


@router.get("/mcp/servers", response_model=McpServerList)
async def list_mcp_servers() -> McpServerList:
    service = get_settings_service()
    try:
        records = await asyncio.to_thread(service.store.list_mcp_servers)
    except Exception as exc:
        raise _http_error(exc) from exc
    return McpServerList(servers=[_server_view(record) for record in records])


@router.post("/mcp/servers", status_code=201, response_model=McpServerView)
async def add_mcp_server(request: McpServerCreate) -> McpServerView:
    """Add a server. Nothing runs yet: a stdio server's ``command_line`` is for
    the user to read before its tools are checked."""

    service = get_settings_service()
    try:
        record = await asyncio.to_thread(_add_server, service, request)
    except Exception as exc:
        raise _http_error(exc) from exc
    _DISCOVERIES.pop(record.id, None)
    await _record_audit(
        "mcp_server_added",
        server=record.id,
        transport=record.transport,
        command_line=command_line(record) or None,
        url=record.url or None,
        secret_env=sorted(record.secret_env),
    )
    return _server_view(record)


@router.post("/mcp/servers/{server_id}/discover", response_model=McpDiscovery)
async def discover_mcp_server(server_id: ServerId) -> McpDiscovery:
    """Connect to a server, list its tools beside the kept ones, and close.

    Nothing is kept but the list itself, in this process, for ``review``.
    """

    service = get_settings_service()
    try:
        settings = await asyncio.to_thread(service.get_settings)
    except Exception as exc:
        raise _http_error(exc) from exc
    if not settings.apps.mcp:
        raise _conflict(
            "Apps & connectors are off. Turn them on in Settings to check a server."
        )
    from .mcp.catalog import pin
    from .mcp.http import AuthorizationRequired
    from .mcp.protocol import McpError

    async with _lock(server_id):
        try:
            record = await asyncio.to_thread(_server_record, service, server_id)
        except Exception as exc:
            raise _http_error(exc) from exc
        secret_values: list[str] = []
        try:
            secret_env = await asyncio.to_thread(_secret_env, record, service.secrets)
            secret_values = list(secret_env.values())
            tools, server_name = await _list_tools(record, secret_env, service.secrets)
        except AuthorizationRequired:
            return McpDiscovery(
                ok=False,
                sign_in_required=True,
                message=(
                    f"{record.name} needs you to sign in. Choose Sign in, finish "
                    "in your browser, then check the server again."
                ),
            )
        except (_Unreachable, McpError) as exc:
            message = _why_unreachable(exc, secret_values)
            return McpDiscovery(ok=False, message=message)
        except SecretStoreError:
            message = (
                f"Flow could not read {record.name}'s secret values from this "
                "computer's credential store."
            )
            return McpDiscovery(ok=False, message=message)
        except (httpx.HTTPError, OSError) as exc:
            message = f"Flow could not reach {record.name}: {exc}"
            return McpDiscovery(ok=False, message=_clean(message, secret_values))
        unique: dict[str, McpTool] = {}
        for tool in tools:
            unique.setdefault(tool.name, tool)
        discovery = _Discovery(
            tools=tuple(unique.values()),
            pins={name: pin(tool) for name, tool in unique.items()},
            server_name=server_name,
            checked_at=utc_now(),
        )
        _DISCOVERIES[record.id] = discovery
        return _discovery_view(record, discovery)


_T = TypeVar("_T")

#: The sign-ins under way, by server.
_SIGNING_IN: dict[str, asyncio.Task[Any]] = {}
#: What the request of a sign-in says when another one took its place.
_SIGN_IN_REPLACED = "This sign-in was ended because you started it again."


async def _only_sign_in(
    server_id: str, sign_in: Callable[[], Awaitable[_T]]
) -> _T | None:
    """Run a sign-in, ending one already under way for the server: its page may
    be closed, and nothing tells Flow that. None when another one ended this."""

    before = _SIGNING_IN.get(server_id)

    async def run() -> _T:
        if before is not None:
            # First, as it may hold the one port the answer can come back to.
            before.cancel()
            await asyncio.wait({before})
        return await sign_in()

    task = asyncio.create_task(run())
    _SIGNING_IN[server_id] = task
    try:
        return await task
    except asyncio.CancelledError:
        if _SIGNING_IN.get(server_id) is task:
            raise  # Flow itself is stopping.
        return None
    finally:
        if _SIGNING_IN.get(server_id) is task:
            del _SIGNING_IN[server_id]


@router.post("/mcp/servers/{server_id}/sign-in", response_model=McpSignIn)
async def sign_in_mcp_server(server_id: ServerId) -> McpSignIn:
    """Sign in to a remote server.

    Flow asks the server where to sign in, opens that page in the user's own
    browser, and waits (up to five minutes) for them to finish there. Signing
    in again meanwhile starts over. The tokens are kept in the system's
    credential store, where the server's connections find them; they are never
    returned or logged.
    """

    service = get_settings_service()
    try:
        record = await asyncio.to_thread(_server_record, service, server_id)
    except Exception as exc:
        raise _http_error(exc) from exc
    if record.transport != "http":
        raise _conflict(f"{record.name} is not a remote server, so it has no sign-in.")
    result = await _only_sign_in(record.id, lambda: _sign_in_remote(service, record))
    return result or McpSignIn(ok=False, message=_SIGN_IN_REPLACED)


async def _sign_in_remote(
    service: SettingsService, record: McpServerRecord
) -> McpSignIn:
    from .mcp.oauth import SignInError
    from .mcp.protocol import CLIENT_INFO, PROTOCOL_VERSION, request

    client = _remote_client()
    try:
        oauth = _oauth_client(record, service.secrets, client)
        headers = {
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": PROTOCOL_VERSION,
        }
        try:
            kept = await oauth.token(None)
        except SignInError as exc:
            return McpSignIn(ok=False, message=str(exc))
        if kept:
            headers["Authorization"] = f"Bearer {kept}"
        probe = request(
            0,
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT_INFO,
            },
        )
        try:
            reply = await client.post(
                record.url, json=probe, headers=headers, timeout=DISCOVER_TIMEOUT_S
            )
        except httpx.HTTPError as exc:
            return McpSignIn(
                ok=False, message=f"Flow could not reach {record.name}: {exc}"
            )
        if reply.status_code != 401:
            message = (
                f"You are signed in to {record.name}."
                if kept
                else f"{record.name} does not need you to sign in."
            )
            return McpSignIn(ok=True, message=message)
        try:
            await oauth.token(reply.headers.get("www-authenticate", ""))
        except SignInError as exc:
            return McpSignIn(ok=False, message=str(exc))
        except httpx.HTTPError as exc:
            return McpSignIn(
                ok=False, message=f"Flow could not reach the sign-in server: {exc}"
            )
    finally:
        with contextlib.suppress(Exception):
            await client.aclose()
    from .mcp.runtime import server_changed

    # A running connection still has the sign-in that stopped working.
    await server_changed(record.id, stop=True)
    await _record_audit("mcp_server_signed_in", server=record.id)
    return McpSignIn(ok=True, message=f"Signed in to {record.name}.")


@router.put("/mcp/servers/{server_id}", response_model=McpServerView)
async def update_mcp_server(
    server_id: ServerId, request: McpServerUpdate
) -> McpServerView:
    """Rename, turn on or off, switch Sending, or set tools' permissions.

    A tool that sends or changes something may be set to Always; it still asks
    each time (mcp/catalog.py ``decide``), and the view says so.
    """

    service = get_settings_service()
    async with _lock(server_id):
        try:
            record = await asyncio.to_thread(_server_record, service, server_id)
            update: dict[str, Any] = {}
            if request.name is not None:
                name = request.name.strip()
                if not name:
                    raise ValueError("A server needs a name.")
                update["name"] = name
            if request.enabled is not None:
                update["enabled"] = request.enabled
            if request.sending is not None:
                update["sending"] = request.sending
            if request.permissions is not None:
                known = {tool.name for tool in record.tools}
                unknown = sorted(set(request.permissions) - known)
                if unknown:
                    raise ValueError(f"{record.name} has no tool {unknown[0][:128]}.")
                update["tools"] = [
                    tool.model_copy(
                        update={
                            "permission": request.permissions.get(
                                tool.name, tool.permission
                            )
                        }
                    )
                    for tool in record.tools
                ]
            saved = await asyncio.to_thread(
                service.store.save_mcp_server, record.model_copy(update=update)
            )
        except Exception as exc:
            raise _http_error(exc) from exc
    from .mcp.runtime import server_changed

    await server_changed(saved.id, stop=not saved.enabled)
    changes = {key: value for key, value in update.items() if key != "tools"}
    if request.permissions:
        changes["permissions"] = request.permissions
    if changes:
        await _record_audit("mcp_server_changed", server=saved.id, **changes)
    return _server_view(saved)


@router.post("/mcp/servers/{server_id}/review", response_model=McpServerView)
async def review_mcp_server(
    server_id: ServerId, request: McpReviewAccept
) -> McpServerView:
    """Keep the tools the last check found as the new approved ones.

    ``pins`` must be exactly what that check returned, so a server that changed
    again after the user looked is not approved unseen.
    """

    from .mcp.catalog import default_permission

    service = get_settings_service()
    async with _lock(server_id):
        try:
            record = await asyncio.to_thread(_server_record, service, server_id)
        except Exception as exc:
            raise _http_error(exc) from exc
        discovery = _DISCOVERIES.get(record.id)
        if discovery is None:
            raise _conflict("Check the server's tools first, then review them.")
        if request.pins != discovery.pins:
            raise _conflict(
                "The server's tools are not the ones you were shown. Check them "
                "again and review the new list."
            )
        unknown = sorted(set(request.permissions) - set(discovery.pins))
        if unknown:
            raise _http_error(
                ValueError(f"There is no tool {unknown[0][:128]} to set.")
            )
        kept = {tool.name: tool for tool in record.tools}
        tools = [
            McpToolRecord(
                name=tool.name,
                title=tool.title,
                description=tool.description,
                input_schema=tool.input_schema,
                read_only=tool.hints.read_only,
                destructive=tool.hints.destructive,
                idempotent=tool.hints.idempotent,
                open_world=tool.hints.open_world,
                pin=discovery.pins[tool.name],
                permission=request.permissions.get(
                    tool.name,
                    _accepted_permission(
                        kept.get(tool.name),
                        discovery.pins[tool.name],
                        default_permission(tool),
                    ),
                ),
            )
            for tool in discovery.tools
        ]
        try:
            saved = await asyncio.to_thread(
                service.store.save_mcp_server,
                record.model_copy(update={"tools": tools}),
            )
        except Exception as exc:
            raise _http_error(exc) from exc
    from .mcp.runtime import server_changed

    await server_changed(saved.id)
    await _record_audit(
        "mcp_tools_reviewed",
        server=saved.id,
        tools=len(tools),
        added=sorted(set(discovery.pins) - set(kept)),
        removed=sorted(set(kept) - set(discovery.pins)),
        changed=sorted(
            name
            for name, tool in kept.items()
            if name in discovery.pins and discovery.pins[name] != tool.pin
        ),
    )
    return _server_view(saved)


@router.delete("/mcp/servers/{server_id}", status_code=204)
async def delete_mcp_server(server_id: ServerId) -> Response:
    """Remove a server and forget its secret values."""

    service = get_settings_service()
    async with _lock(server_id):
        try:
            record = await asyncio.to_thread(_server_record, service, server_id)
            await asyncio.to_thread(service.store.delete_mcp_server, server_id)
        except Exception as exc:
            raise _http_error(exc) from exc
        _DISCOVERIES.pop(server_id, None)
    from .mcp.runtime import oauth_reference, server_changed

    # Its process ends now, not when it would have been idle for a while.
    await server_changed(server_id, stop=True)
    # Its secret values, and its sign-in when it had one.
    signed_in = oauth_reference(server_id, service.secrets)
    for reference in (*record.secret_env.values(), signed_in):
        try:
            await asyncio.to_thread(service.secrets.delete, reference)
        except SecretStoreError:
            _log.warning("Could not delete a secret value of MCP server %s", server_id)
    _LOCKS.pop(server_id, None)
    await _record_audit("mcp_server_removed", server=server_id)
    return Response(status_code=204)


# ---- built-in connectors -----------------------------------------------------
#
# Outlook and Teams run inside Flow as MCP servers (app/connectors). Turning
# one on keeps a ``transport="builtin"`` server row under the connector's id,
# so its tools are found, pinned, permitted and called like any other
# server's; its per-tool permissions use PUT /mcp/servers/{id}.

ConnectorId = Annotated[str, ApiPath(pattern=r"^[a-z]{1,24}$")]
ConnectorState = Literal["needs_setup", "signed_out", "signed_in"]


class ConnectorView(_Response):
    id: str
    name: str
    description: str
    provider: str
    #: Its sign-in: no app id yet, signed out, or signed in.
    state: ConnectorState
    #: What to do next, in words for the user ("" when signed in).
    message: str
    #: The app (client) id it signs in with: a public id, not a secret.
    client_id: str | None
    #: The environment variable read for the app id when none is set here.
    client_id_env: str
    enabled: bool
    sending: bool
    tools: list[McpToolView]


class ConnectorList(_Response):
    connectors: list[ConnectorView]


class ConnectorUpdate(_Request):
    enabled: bool | None = None
    sending: bool | None = None
    #: A new app id; an empty string clears it. Left out: unchanged.
    client_id: str | None = Field(default=None, max_length=256)


class ConnectorSignIn(_Response):
    """How signing in went. No token is ever returned."""

    ok: bool
    message: str
    connector: ConnectorView


def _connector_info(connector_id: str) -> ConnectorInfo:
    from .connectors import CONNECTORS

    info = CONNECTORS.get(connector_id)
    if info is None:
        raise SettingsNotFoundError(f"There is no built-in connector '{connector_id}'.")
    return info


def _connector_record(
    service: SettingsService, connector_id: str
) -> McpServerRecord | None:
    return next(
        (r for r in service.store.list_mcp_servers() if r.id == connector_id), None
    )


def _connector_tools(
    info: ConnectorInfo, kept: McpServerRecord | None
) -> list[McpToolRecord]:
    """The connector's tools as this Flow builds them, pinned, keeping the
    permission the user chose for each one still offered."""

    from .mcp.catalog import default_permission, pin

    chosen = {tool.name: tool.permission for tool in kept.tools} if kept else {}
    return [
        McpToolRecord(
            name=tool.name,
            title=tool.title[:200],
            description=tool.description[:2_000],
            input_schema=tool.input_schema,
            read_only=tool.hints.read_only,
            destructive=tool.hints.destructive,
            idempotent=tool.hints.idempotent,
            open_world=tool.hints.open_world,
            pin=pin(tool),
            permission=chosen.get(tool.name, default_permission(tool)),
        )
        for tool in info.tools()
    ]


def _connector_view(service: SettingsService, info: ConnectorInfo) -> ConnectorView:
    """Reads the store and the credential store: call it off the event loop."""

    from .connectors import status

    record = _connector_record(service, info.id)
    client_id = record.client_id if record else None
    state = status(info.id, service.secrets, client_id=client_id)
    shown = record or McpServerRecord(
        id=info.id,
        name=info.name,
        transport="builtin",
        enabled=False,
        tools=_connector_tools(info, None),
    )
    return ConnectorView(
        id=info.id,
        name=info.name,
        description=info.description,
        provider=info.provider,
        state=state.state,
        message=state.message,
        client_id=client_id,
        client_id_env=info.client_id_env,
        enabled=record.enabled if record else False,
        sending=record.sending if record else False,
        tools=[_tool_view(shown, tool) for tool in shown.tools],
    )


@router.get("/connectors", response_model=ConnectorList)
async def list_connectors() -> ConnectorList:
    from .connectors import CONNECTORS

    service = get_settings_service()

    def views() -> list[ConnectorView]:
        return [_connector_view(service, info) for info in CONNECTORS.values()]

    try:
        return ConnectorList(connectors=await asyncio.to_thread(views))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/connectors/{connector_id}", response_model=ConnectorView)
async def update_connector(
    connector_id: ConnectorId, request: ConnectorUpdate
) -> ConnectorView:
    """Turn a connector on or off, allow its sending, or set its app id."""

    service = get_settings_service()

    def apply() -> ConnectorView:
        info = _connector_info(connector_id)
        kept = _connector_record(service, connector_id)
        client_id = kept.client_id if kept else None
        if request.client_id is not None:
            client_id = request.client_id.strip() or None
        service.store.save_mcp_server(
            McpServerRecord(
                id=info.id,
                name=info.name,
                transport="builtin",
                client_id=client_id,
                enabled=(
                    request.enabled
                    if request.enabled is not None
                    else (kept.enabled if kept else False)
                ),
                sending=(
                    request.sending
                    if request.sending is not None
                    else (kept.sending if kept else False)
                ),
                tools=_connector_tools(info, kept),
                created_at=kept.created_at if kept else utc_now(),
            )
        )
        return _connector_view(service, info)

    async with _lock(connector_id):
        try:
            view = await asyncio.to_thread(apply)
        except Exception as exc:
            raise _http_error(exc) from exc
    from .mcp.runtime import server_changed

    # Its app id is read when it starts, so a new one needs a new start.
    await server_changed(
        connector_id, stop=not view.enabled or request.client_id is not None
    )
    await _record_audit(
        "connector_changed",
        connector=connector_id,
        enabled=view.enabled,
        sending=view.sending,
    )
    return view


@router.post("/connectors/{connector_id}/sign-in", response_model=ConnectorSignIn)
async def sign_in_connector(connector_id: ConnectorId) -> ConnectorSignIn:
    """Sign in to a connector's service in the user's own browser (up to five
    minutes). Signing in again meanwhile starts over. The tokens are kept in the
    system's credential store."""

    from .connectors import sign_in
    from .connectors.base import ConnectorError

    service = get_settings_service()
    try:
        info = _connector_info(connector_id)
        record = await asyncio.to_thread(_connector_record, service, connector_id)
    except Exception as exc:
        raise _http_error(exc) from exc

    async def run() -> bool:
        await sign_in(
            connector_id,
            service.secrets,
            client_id=record.client_id if record else None,
            open_browser=open_sign_in_page,
        )
        return True

    ok, message = True, f"Signed in to {info.name}."
    try:
        if await _only_sign_in(connector_id, run) is None:
            ok, message = False, _SIGN_IN_REPLACED
    except ConnectorError as exc:
        ok, message = False, str(exc)
    if ok:
        await _record_audit("connector_signed_in", connector=connector_id)
    view = await asyncio.to_thread(_connector_view, service, info)
    return ConnectorSignIn(ok=ok, message=message, connector=view)


@router.post("/connectors/{connector_id}/sign-out", response_model=ConnectorView)
async def sign_out_connector(connector_id: ConnectorId) -> ConnectorView:
    """Forget a connector's sign-in. Its settings stay."""

    from .connectors import sign_out

    service = get_settings_service()

    def apply() -> ConnectorView:
        info = _connector_info(connector_id)
        sign_out(connector_id, service.secrets)
        return _connector_view(service, info)

    try:
        view = await asyncio.to_thread(apply)
    except Exception as exc:
        raise _http_error(exc) from exc
    await _record_audit("connector_signed_out", connector=connector_id)
    return view


# ---- skills ------------------------------------------------------------------


class SkillView(_Response):
    """An installed skill as the model is told of it: never its instructions."""

    name: str
    description: str


class SkillProblemView(_Response):
    """A folder that looks like a skill and could not be used, and why."""

    name: str
    message: str


class SkillList(_Response):
    #: Where skills are installed. It need not exist yet.
    folder: str
    skills: list[SkillView]
    problems: list[SkillProblemView]


@router.get("/skills", response_model=SkillList)
async def list_skills() -> SkillList:
    """The skills in Flow's data folder, read now, as a new task reads them."""

    from . import config as config_module
    from .skills import SkillLibrary

    folder = config_module.config.data_dir / "skills"
    library = await asyncio.to_thread(SkillLibrary.load, folder)
    return SkillList(
        folder=str(folder),
        skills=[
            SkillView(name=skill.name, description=skill.summary)
            for skill in library.list()
        ],
        problems=[
            SkillProblemView(
                name=os.path.basename(problem.folder),
                message=f"{problem.reason[:1].upper()}{problem.reason[1:]}.",
            )
            for problem in library.problems
        ],
    )


__all__ = [
    "DISCOVER_TIMEOUT_S",
    "RESERVED_IDS",
    "START_TIMEOUT_S",
    "AccessGrantList",
    "Blocklist",
    "ConnectorList",
    "ConnectorSignIn",
    "ConnectorUpdate",
    "ConnectorView",
    "McpDiscovery",
    "McpReviewAccept",
    "McpServerCreate",
    "McpServerList",
    "McpServerUpdate",
    "McpServerView",
    "SkillList",
    "command_line",
    "forget_discoveries",
    "http_client",
    "router",
]
