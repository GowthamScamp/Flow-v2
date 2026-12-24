"""Signing in to Microsoft, Google and Slack for the built-in connectors.

OAuth 2 authorization code with PKCE (S256). The provider's sign-in page opens
in the user's browser, and the answer comes back to a one-time listener on
this computer, the loopback redirect desktop apps use (RFC 8252 §7.3): at
``http://localhost:<port>`` for Microsoft, at ``http://127.0.0.1:<port>/callback``
for Google and Slack.

- **Client ids** come from the connector's configuration: a value passed in,
  or ``FLOW_MS_CLIENT_ID``, ``FLOW_GOOGLE_CLIENT_ID``, ``FLOW_SLACK_CLIENT_ID``.
  Flow has no registered app ids yet, so a missing one says what to set up.
  Google's desktop clients and Slack apps also have a client secret, which for
  an installed app is not confidential (``FLOW_GOOGLE_CLIENT_SECRET``,
  ``FLOW_SLACK_CLIENT_SECRET``); Microsoft needs none.
- **Tokens** are kept in the settings SecretStore, in pieces: Windows
  Credential Manager holds 2,560 bytes a credential, and a Microsoft access
  token alone is larger. A token is refreshed a minute before it expires, and
  once more when a service answers 401.
- Nothing here logs or returns a token, and each token is registered with the
  audit redactor as soon as Flow has it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import errno
import json
import os
import re
import secrets
import time
from collections.abc import AsyncIterator, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any, Literal
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from ..audit import register_secret
from ..mcp.oauth import SecretKeeper, close_listener, pkce_pair
from .base import ApiError, ConnectorError, NeedsSetup, NotSignedIn, SignInFailed

#: How long the user has to finish signing in.
SIGN_IN_TIMEOUT_S = 300.0
#: A token this close to its expiry is refreshed first.
REFRESH_MARGIN_S = 60.0
#: How long a token request may take.
TOKEN_TIMEOUT_S = 20.0
#: Where the provider sends the browser back to, unless it says otherwise.
CALLBACK_PATH = "/callback"
#: How many ports are tried for one that is free on 127.0.0.1 and ::1 alike.
_PORT_TRIES = 5
#: What binding a port says when another program has it.
_PORT_TAKEN = frozenset({errno.EADDRINUSE, errno.EACCES})

Status = Literal["needs_setup", "signed_out", "signed_in"]

_ERROR_CODE = re.compile(r"[^a-z0-9_.\-]+")
#: Refresh answers that mean the sign-in is over, not that the server is down.
_GONE = frozenset({400, 401, 403})


@dataclass(frozen=True)
class Provider:
    """Where one provider signs users in, and how its answers look."""

    id: str
    name: str
    authorize_url: str
    token_url: str
    client_id_env: str
    client_secret_env: str = ""
    #: What the owner registers, said when the client id is missing.
    setup: str = ""
    #: Slack asks for a user token's scopes as ``user_scope``, comma separated.
    scope_param: str = "scope"
    scope_separator: str = " "
    extra: tuple[tuple[str, str], ...] = ()
    #: Microsoft wants the scopes again when a code is traded or refreshed.
    scope_on_token: bool = False
    #: The listener's port. 0 is any free one: Microsoft and Google ignore the
    #: port of a loopback redirect. Slack matches it exactly, so it is fixed.
    default_port: int = 0
    port_env: str = ""
    #: The redirect address, which must be the one registered but for the port.
    redirect_host: Literal["127.0.0.1", "localhost"] = "127.0.0.1"
    redirect_path: str = CALLBACK_PATH
    #: Slack's token answers carry the user token under ``authed_user``.
    slack_tokens: bool = False


MICROSOFT = Provider(
    id="microsoft",
    name="Microsoft",
    authorize_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
    token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
    client_id_env="FLOW_MS_CLIENT_ID",
    setup=(
        "register an app in Microsoft Entra ID (App registrations) for accounts "
        "in any organisational directory and personal Microsoft accounts, add "
        "the platform 'Mobile and desktop applications' with the redirect URI "
        "http://localhost, and allow public client flows"
    ),
    extra=(("prompt", "select_account"),),
    scope_on_token=True,
    # Entra's form refuses an http address on 127.0.0.1. It takes
    # http://localhost, and ignores the port of that one only.
    redirect_host="localhost",
    redirect_path="",
)
GOOGLE = Provider(
    id="google",
    name="Google",
    authorize_url="https://accounts.google.com/o/oauth2/v2/auth",
    token_url="https://oauth2.googleapis.com/token",
    client_id_env="FLOW_GOOGLE_CLIENT_ID",
    client_secret_env="FLOW_GOOGLE_CLIENT_SECRET",
    setup=(
        "create an OAuth client of type 'Desktop app' in Google Cloud Console, "
        "with the Gmail API turned on"
    ),
    # Without these Google gives no refresh token, and the sign-in lasts an hour.
    extra=(("access_type", "offline"), ("prompt", "consent")),
)
SLACK = Provider(
    id="slack",
    name="Slack",
    authorize_url="https://slack.com/oauth/v2/authorize",
    token_url="https://slack.com/api/oauth.v2.access",
    client_id_env="FLOW_SLACK_CLIENT_ID",
    client_secret_env="FLOW_SLACK_CLIENT_SECRET",
    setup=(
        "create a Slack app with the redirect URL http://127.0.0.1:47731/callback "
        "and the user token scopes Flow asks for"
    ),
    scope_param="user_scope",
    scope_separator=",",
    default_port=47731,
    port_env="FLOW_SLACK_REDIRECT_PORT",
    slack_tokens=True,
)

PROVIDERS: Mapping[str, Provider] = {
    provider.id: provider for provider in (MICROSOFT, GOOGLE, SLACK)
}


@dataclass
class StoredTokens:
    access_token: str
    refresh_token: str | None
    expires_at: float | None
    client_id: str
    scope: str = ""

    def expired(self, now: float) -> bool:
        return self.expires_at is not None and now >= self.expires_at - REFRESH_MARGIN_S


# ---- where tokens are kept ------------------------------------------------------

#: Reference kinds a SecretStore keeps under a name Flow chooses: the system's
#: credential store first, then (with no durable store) process memory.
_KINDS = ("keyring:", "memory:")


class TokenVault:
    """One connector's tokens in the SecretStore, split into small pieces.

    The record is JSON, base64url-encoded so no piece starts or ends with a
    space the store would strip, and cut into ``PIECE_CHARS`` pieces kept as
    ``<name>.0``, ``<name>.1``…; ``<name>`` itself holds how many there are.
    """

    PIECE_CHARS = 1_200
    MAX_PIECES = 12

    def __init__(self, secrets_store: SecretKeeper, name: str) -> None:
        self._secrets = secrets_store
        self._name = name
        # As mcp/runtime.oauth_reference names them: the credential store when
        # the store is durable, else this process's memory. A store that keeps
        # a piece elsewhere is followed (``_put``).
        durable = getattr(secrets_store, "durable", True)
        self._kind = _KINDS[0] if durable is not False else _KINDS[1]

    def _read(self, reference: str) -> str | None:
        try:
            return self._secrets.get(reference)
        except Exception as exc:
            raise ConnectorError(
                "Flow could not read a kept sign-in from the credential store "
                f"({type(exc).__name__})."
            ) from None

    def _count(self, kind: str) -> int | None:
        head = self._read(f"{kind}{self._name}")
        if not head or not head.startswith("v1:"):
            return None
        try:
            count = int(head[3:])
        except ValueError:
            return None
        return count if 0 < count <= self.MAX_PIECES else None

    def load(self) -> StoredTokens | None:
        for kind in _KINDS:
            count = self._count(kind)
            if count is None:
                continue
            self._kind = kind
            pieces = [
                self._read(f"{kind}{self._name}.{index}") for index in range(count)
            ]
            if any(piece is None for piece in pieces):
                return None
            try:
                raw = base64.urlsafe_b64decode("".join(p or "" for p in pieces))
                data = json.loads(raw)
                tokens = StoredTokens(
                    access_token=str(data["access_token"]),
                    refresh_token=data.get("refresh_token") or None,
                    expires_at=data.get("expires_at"),
                    client_id=str(data.get("client_id") or ""),
                    scope=str(data.get("scope") or ""),
                )
            except (ValueError, KeyError, TypeError):
                return None
            register_secret(tokens.access_token)
            register_secret(tokens.refresh_token)
            return tokens
        return None

    def _put(self, name: str, value: str) -> None:
        wanted = f"{self._kind}{name}"
        try:
            kept = self._secrets.put(value, reference=wanted)
            if kept != wanted:
                # This store keeps values elsewhere (in memory, with no
                # credential manager): name the pieces there instead.
                self._secrets.delete(kept)
                kind = kept.split(":", 1)[0] + ":"
                if kind == self._kind or kind not in _KINDS:
                    raise ConnectorError("The credential store renamed the sign-in.")
                self._kind = kind
                self._put(name, value)
        except ConnectorError:
            raise
        except Exception as exc:
            raise ConnectorError(
                "Flow could not keep the sign-in in the credential store "
                f"({type(exc).__name__})."
            ) from None

    def save(self, tokens: StoredTokens) -> None:
        encoded = base64.urlsafe_b64encode(
            json.dumps(asdict(tokens), separators=(",", ":")).encode()
        ).decode("ascii")
        pieces = [
            encoded[start : start + self.PIECE_CHARS]
            for start in range(0, len(encoded), self.PIECE_CHARS)
        ]
        if len(pieces) > self.MAX_PIECES:
            raise ConnectorError("The sign-in's tokens are too large to keep.")
        before = self._count(self._kind) or 0
        for index, piece in enumerate(pieces):
            self._put(f"{self._name}.{index}", piece)
        self._put(self._name, f"v1:{len(pieces)}")
        for index in range(len(pieces), before):
            self._delete(f"{self._kind}{self._name}.{index}")

    def _delete(self, reference: str) -> None:
        with contextlib.suppress(Exception):
            self._secrets.delete(reference)

    def clear(self) -> None:
        for kind in _KINDS:
            count = self._count(kind)
            if count is None:
                continue
            self._delete(f"{kind}{self._name}")
            for index in range(count):
                self._delete(f"{kind}{self._name}.{index}")


# ---- the browser's answer ---------------------------------------------------

_PAGE = (
    "<!doctype html><meta charset=utf-8><title>Flow</title>"
    "<p style='font:16px system-ui;margin:3em'>{}</p>"
)
_SIGNED_IN = "You are signed in. You can close this tab and go back to Flow."
_NOT_SIGNED_IN = (
    "Signing in did not finish. You can close this tab and go back to Flow."
)
_STALE = "This is not the sign-in Flow is waiting for. Start it again from Flow."


class LoopbackListener:
    """A one-time listener on this computer for the sign-in answer.

    It accepts only an answer carrying the ``state`` Flow sent, so another
    program on the computer cannot end or spoil a sign-in by calling first.
    Nothing outside the computer reaches it: it listens on 127.0.0.1, and for
    a redirect to ``localhost`` on ::1 too, where some computers look first.
    """

    def __init__(
        self,
        *,
        port: int = 0,
        host: Literal["127.0.0.1", "localhost"] = "127.0.0.1",
        path: str = CALLBACK_PATH,
    ) -> None:
        self._port = port
        self._host = host
        self._path = path
        self._state = ""
        self._servers: list[asyncio.Server] = []
        self._connections: set[asyncio.Task[Any]] = set()
        self._answer: asyncio.Future[dict[str, str]] | None = None
        self.redirect_uri = ""

    async def start(self, state: str) -> str:
        self._state = state
        self._answer = asyncio.get_running_loop().create_future()
        port = await self._listen()
        self.redirect_uri = f"http://{self._host}:{port}{self._path}"
        return self.redirect_uri

    async def _listen(self) -> int:
        tries = _PORT_TRIES
        while True:
            tries -= 1
            server = await asyncio.start_server(self._handle, "127.0.0.1", self._port)
            self._servers.append(server)
            port = int(server.sockets[0].getsockname()[1])
            if self._host != "localhost":
                return port
            try:
                self._servers.append(
                    await asyncio.start_server(self._handle, "::1", port)
                )
            except OSError as exc:
                if exc.errno in _PORT_TAKEN and self._port == 0 and tries:
                    # Another program has this port on ::1, and could be given
                    # the answer in Flow's place.
                    await self.close()
                    continue
                # Else the computer has no IPv6, and localhost is 127.0.0.1.
            return port

    async def wait(self, timeout_s: float) -> dict[str, str]:
        if self._answer is None:
            raise SignInFailed("The sign-in listener is not running.")
        try:
            async with asyncio.timeout(timeout_s):
                return await self._answer
        except TimeoutError:
            raise SignInFailed(
                "Signing in took too long. Start it again from Flow."
            ) from None

    async def close(self) -> None:
        servers, self._servers = self._servers, []
        await close_listener(servers, self._connections)

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._connections.add(task)
            task.add_done_callback(self._connections.discard)
        try:
            async with asyncio.timeout(10):
                line = await reader.readline()
                for _ in range(100):
                    header = await reader.readline()
                    if header in (b"\r\n", b"\n", b""):
                        break
            parts = line.decode("latin-1").split(" ")
            target = urlsplit(parts[1]) if len(parts) >= 3 else None
            if target is None or target.path != (self._path or "/"):
                self._reply(writer, 404, "Not found.")
                return
            if parts[0] != "GET":
                self._reply(writer, 405, "Not allowed.")
                return
            query = {key: values[0] for key, values in parse_qs(target.query).items()}
            if not secrets.compare_digest(query.get("state", ""), self._state):
                self._reply(writer, 400, _STALE)
                return
            signed_in = "code" in query and "error" not in query
            self._reply(writer, 200, _SIGNED_IN if signed_in else _NOT_SIGNED_IN)
            if self._answer is not None and not self._answer.done():
                self._answer.set_result(query)
        except (TimeoutError, OSError, UnicodeError, ValueError):
            return
        finally:
            with contextlib.suppress(OSError):
                await writer.drain()
                writer.close()

    @staticmethod
    def _reply(writer: asyncio.StreamWriter, status: int, text: str) -> None:
        reason = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(
            status, "Method Not Allowed"
        )
        body = _PAGE.format(text).encode()
        writer.write(
            f"HTTP/1.1 {status} {reason}\r\n"
            "Content-Type: text/html; charset=utf-8\r\n"
            "Cache-Control: no-store\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )


# ---- one connector's sign-in -----------------------------------------------------


def _code(value: object) -> str:
    """A provider's error code, safe to show: short, plain characters."""

    return _ERROR_CODE.sub("", str(value).lower())[:60] or "unknown"


def _open_in_browser(url: str) -> bool:
    import webbrowser

    return webbrowser.open(url)


class ConnectorAuth:
    """Sign-in for one connector: its provider, its scopes, its kept tokens."""

    def __init__(
        self,
        connector_id: str,
        connector_name: str,
        provider: Provider,
        scopes: Sequence[str],
        secrets_store: SecretKeeper,
        *,
        client_id: str | None = None,
        client_secret: str | None = None,
        environ: Mapping[str, str] | None = None,
        http: httpx.AsyncClient | None = None,
        open_browser: Callable[[str], object] | None = None,
        clock: Callable[[], float] = time.time,
        sign_in_timeout_s: float = SIGN_IN_TIMEOUT_S,
    ) -> None:
        self.connector_id = connector_id
        self.name = connector_name
        self.provider = provider
        self.scopes = tuple(scopes)
        self._vault = TokenVault(secrets_store, f"flow.connector.{connector_id}")
        self._client_id = (client_id or "").strip() or None
        self._client_secret = (client_secret or "").strip() or None
        self._environ = environ
        self._http = http
        self._open_browser = open_browser or _open_in_browser
        self._clock = clock
        self._sign_in_timeout_s = sign_in_timeout_s
        self._lock = asyncio.Lock()

    # ---- configuration ---------------------------------------------------------

    def _env(self, name: str) -> str:
        if not name:
            return ""
        source = self._environ if self._environ is not None else os.environ
        return (source.get(name) or "").strip()

    def client_id(self) -> str:
        """The provider app's client id, or ``NeedsSetup`` saying what to do."""

        found = self._client_id or self._env(self.provider.client_id_env)
        if found:
            return found
        raise NeedsSetup(
            f"{self.name} needs setup: Flow has no {self.provider.name} app id yet. "
            f"To set it up, {self.provider.setup}, then set "
            f"{self.provider.client_id_env} to its client id (or enter it in "
            "Settings → Apps & connectors) and sign in."
        )

    def _secret(self) -> str | None:
        return self._client_secret or self._env(self.provider.client_secret_env) or None

    def _port(self) -> int:
        text = self._env(self.provider.port_env)
        if text.isdigit() and 0 < int(text) < 65536:
            return int(text)
        return self.provider.default_port

    def _scope(self) -> str:
        return self.provider.scope_separator.join(self.scopes)

    def not_signed_in(self) -> NotSignedIn:
        return NotSignedIn(
            f"{self.name} is not signed in. "
            f"Sign in to {self.name} in Settings → Apps & connectors."
        )

    # ---- state -----------------------------------------------------------------

    def status(self) -> Status:
        if self._vault.load() is not None:
            return "signed_in"
        try:
            self.client_id()
        except NeedsSetup:
            return "needs_setup"
        return "signed_out"

    def sign_out(self) -> None:
        """Forget the kept tokens. The provider's own grant stays until the
        user removes it there."""

        self._vault.clear()

    # ---- tokens ----------------------------------------------------------------

    async def access_token(self) -> str:
        """A current access token: kept, or refreshed when about to expire."""

        async with self._lock:
            tokens = self._vault.load()
            if tokens is None:
                self.client_id()  # A missing app id says so first.
                raise self.not_signed_in()
            if not tokens.expired(self._clock()):
                return tokens.access_token
            return (await self._refresh(tokens)).access_token

    async def refresh(self, stale: str) -> str:
        """A new access token after a service refused ``stale`` (401).

        When another call refreshed meanwhile, its token is used instead.
        """

        async with self._lock:
            tokens = self._vault.load()
            if tokens is None:
                raise self.not_signed_in()
            if tokens.access_token != stale and not tokens.expired(self._clock()):
                return tokens.access_token
            return (await self._refresh(tokens)).access_token

    async def _refresh(self, tokens: StoredTokens) -> StoredTokens:
        if not tokens.refresh_token:
            self._vault.clear()
            raise NotSignedIn(
                f"Your {self.name} sign-in has expired. "
                f"Sign in to {self.name} in Settings → Apps & connectors."
            )
        client_id = tokens.client_id or self.client_id()
        form = {
            "grant_type": "refresh_token",
            "refresh_token": tokens.refresh_token,
            "client_id": client_id,
        }
        if self.provider.scope_on_token:
            form["scope"] = self._scope()
        secret = self._secret()
        if secret:
            form["client_secret"] = secret
        try:
            fresh = await self._exchange(form, client_id, previous=tokens)
        except SignInFailed as exc:
            if exc.status in _GONE:
                self._vault.clear()
                raise NotSignedIn(
                    f"Your {self.name} sign-in has expired or was revoked. "
                    f"Sign in to {self.name} in Settings → Apps & connectors."
                ) from None
            raise ApiError(str(exc)) from None
        if self._vault.load() is None:
            # Signed out while the refresh was under way: it stays signed out.
            raise self.not_signed_in()
        self._vault.save(fresh)
        return fresh

    # ---- signing in --------------------------------------------------------------

    async def sign_in(self) -> None:
        """Open the provider's sign-in page and keep the tokens it gives.

        Waits until the browser comes back, at most ``SIGN_IN_TIMEOUT_S``.
        """

        client_id = self.client_id()
        verifier, challenge = pkce_pair()
        state = secrets.token_urlsafe(24)
        listener = LoopbackListener(
            port=self._port(),
            host=self.provider.redirect_host,
            path=self.provider.redirect_path,
        )
        try:
            try:
                redirect_uri = await listener.start(state)
            except OSError as exc:
                raise SignInFailed(
                    f"Flow could not listen on 127.0.0.1:{self._port()} for the "
                    f"sign-in answer ({exc.strerror or type(exc).__name__})."
                ) from None
            query = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                self.provider.scope_param: self._scope(),
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                **dict(self.provider.extra),
            }
            opened = self._open_browser(
                f"{self.provider.authorize_url}?{urlencode(query)}"
            )
            if opened is False:
                raise SignInFailed("Flow could not open your browser to sign in.")
            answer = await listener.wait(self._sign_in_timeout_s)
        finally:
            await listener.close()
        if "error" in answer:
            raise SignInFailed(
                f"{self.provider.name} did not sign you in ({_code(answer['error'])})."
            )
        code = answer.get("code")
        if not code:
            raise SignInFailed(f"{self.provider.name}'s answer had no sign-in code.")
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "code_verifier": verifier,
        }
        if self.provider.scope_on_token:
            form["scope"] = self._scope()
        secret = self._secret()
        if secret:
            form["client_secret"] = secret
        async with self._lock:
            self._vault.save(await self._exchange(form, client_id, previous=None))

    @contextlib.asynccontextmanager
    async def _client(self) -> AsyncIterator[httpx.AsyncClient]:
        if self._http is not None:
            yield self._http
            return
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(TOKEN_TIMEOUT_S, connect=10.0),
            follow_redirects=False,
        ) as client:
            yield client

    async def _exchange(
        self, form: dict[str, str], client_id: str, *, previous: StoredTokens | None
    ) -> StoredTokens:
        name = self.provider.name
        try:
            async with self._client() as client:
                reply = await client.post(
                    self.provider.token_url,
                    data=form,
                    headers={"Accept": "application/json"},
                )
        except httpx.TimeoutException:
            raise ApiError(f"{name}'s sign-in server did not answer in time.") from None
        except httpx.HTTPError as exc:
            raise ApiError(
                f"Flow could not reach {name}'s sign-in server ({type(exc).__name__})."
            ) from None
        try:
            body: Any = reply.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise SignInFailed(
                f"{name}'s sign-in server gave an answer Flow could not read "
                f"(HTTP {reply.status_code}).",
                status=reply.status_code,
            )
        refused = reply.status_code != 200 or (
            self.provider.slack_tokens and body.get("ok") is not True
        )
        if refused:
            status = reply.status_code if reply.status_code != 200 else 400
            raise SignInFailed(
                f"{name} refused the sign-in ({_code(body.get('error'))}).",
                status=status,
            )
        tokens = self._tokens(body, client_id, previous)
        if tokens is None:
            raise SignInFailed(f"{name}'s sign-in server gave no token.", status=400)
        return tokens

    def _tokens(
        self, body: dict[str, Any], client_id: str, previous: StoredTokens | None
    ) -> StoredTokens | None:
        source = body
        user = body.get("authed_user")
        if (
            self.provider.slack_tokens
            and isinstance(user, dict)
            and user.get("access_token")
        ):
            source = user
        access = source.get("access_token")
        if not isinstance(access, str) or not access:
            return None
        refresh = source.get("refresh_token")
        expires_in = source.get("expires_in")
        scope = source.get("scope")
        register_secret(access)
        register_secret(refresh if isinstance(refresh, str) else None)
        return StoredTokens(
            access_token=access,
            refresh_token=refresh
            if isinstance(refresh, str) and refresh
            else (previous.refresh_token if previous else None),
            expires_at=self._clock() + float(expires_in)
            if isinstance(expires_in, int | float) and not isinstance(expires_in, bool)
            else None,
            client_id=client_id,
            scope=scope
            if isinstance(scope, str)
            else (previous.scope if previous else ""),
        )


__all__ = [
    "CALLBACK_PATH",
    "GOOGLE",
    "MICROSOFT",
    "PROVIDERS",
    "REFRESH_MARGIN_S",
    "SIGN_IN_TIMEOUT_S",
    "SLACK",
    "ConnectorAuth",
    "LoopbackListener",
    "Provider",
    "Status",
    "StoredTokens",
    "TokenVault",
]
