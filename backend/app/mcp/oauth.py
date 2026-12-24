"""Signing in to a remote MCP server (MCP 2025-06-18 authorization).

A server that needs sign-in answers 401 with where its metadata is (RFC 9728).
Flow then:

1. reads the server's protected-resource metadata for its authorization
   server, and that server's metadata (RFC 8414, or OpenID discovery);
2. registers itself as a client when the server allows it (RFC 7591), or uses
   a client id the user gave;
3. opens the sign-in page in the user's browser, with PKCE (S256) and a state,
   and the answer comes back to a one-time listener on 127.0.0.1;
4. exchanges the code for tokens, naming the server as the resource
   (RFC 8707), and keeps them in the system's credential store.

A kept token is refreshed when it has expired. Nothing here sends a token to
any host but the server's own authorization server and the server itself.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import re
import secrets
import time
import webbrowser
from collections.abc import Awaitable, Callable, Collection, Iterable
from dataclasses import asdict, dataclass
from typing import Any, Protocol
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import httpx

from ..audit import register_secret
from ..settings.models import https_or_loopback
from .protocol import McpError

#: How long the user has to finish signing in.
SIGN_IN_TIMEOUT_S = 300.0
#: How long closing the listener waits for what the browser left open.
CLOSE_TIMEOUT_S = 1.0
_RESOURCE_METADATA = re.compile(r'resource_metadata="([^"]+)"')
_SCOPE = re.compile(r'scope="([^"]+)"')
#: Answers to a refresh that mean the sign-in is over. Any other failure (the
#: network, a server that is down) says nothing of the kept tokens.
_GONE = frozenset({400, 401, 403})


class SecretKeeper(Protocol):
    """The part of the settings SecretStore this uses."""

    def put(self, value: str, *, reference: str | None = None) -> str: ...

    def get(self, reference: str) -> str | None: ...

    def delete(self, reference: str) -> None: ...


@dataclass
class Tokens:
    access_token: str
    refresh_token: str | None
    expires_at: float | None
    client_id: str
    token_endpoint: str

    def expired(self, now: float) -> bool:
        return self.expires_at is not None and now >= self.expires_at - 60


class SignInError(McpError):
    """Signing in did not finish: the user closed it, or the server refused.

    ``status`` is the HTTP status the sign-in server answered, when it did.
    """

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def pkce_pair() -> tuple[str, str]:
    """A PKCE verifier and its S256 challenge."""

    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


async def close_listener(
    servers: Iterable[asyncio.Server], connections: Collection[asyncio.Task[Any]]
) -> None:
    """Stop listening for a sign-in answer, within ``CLOSE_TIMEOUT_S``.

    Browsers open spare connections and send nothing on them. Waiting for one
    held a finished sign-in up for ten seconds, so what is still open after a
    moment is ended.
    """

    servers = list(servers)
    for server in servers:
        server.close()
    with contextlib.suppress(Exception):
        async with asyncio.timeout(CLOSE_TIMEOUT_S):
            for server in servers:
                await server.wait_closed()
    for connection in list(connections):
        connection.cancel()


def _same_origin_or_https(url: str) -> str:
    if not https_or_loopback(url):
        raise SignInError("A sign-in address must use https.")
    return url


class OAuthClient:
    """Sign-in for one server, its tokens kept under ``reference``."""

    def __init__(
        self,
        server_url: str,
        *,
        secrets_store: SecretKeeper,
        reference: str,
        client_id: str | None = None,
        open_browser: Callable[[str], object] = webbrowser.open,
        http: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._server_url = server_url
        self._secrets = secrets_store
        self._reference = reference
        self._client_id = client_id
        self._open_browser = open_browser
        self._http = http
        self._clock = clock
        self._lock = asyncio.Lock()

    def kept(self) -> Tokens | None:
        try:
            raw = self._secrets.get(self._reference)
        except Exception as exc:
            raise SignInError(
                "Flow could not read the kept sign-in from this computer's "
                f"credential store ({type(exc).__name__})."
            ) from None
        if not raw:
            return None
        try:
            tokens = Tokens(**json.loads(raw))
        except (ValueError, TypeError):
            return None
        register_secret(tokens.access_token)
        register_secret(tokens.refresh_token)
        return tokens

    def forget(self) -> None:
        with contextlib.suppress(Exception):
            self._secrets.delete(self._reference)

    async def token(self, challenge: str | None) -> str | None:
        """A token for the server: kept, refreshed, or signed in for.

        ``challenge`` is the 401's WWW-Authenticate header, or None before the
        first request, when only a kept token is offered.
        """

        async with self._lock:
            tokens = self.kept()
            if tokens is not None and challenge is None:
                if not tokens.expired(self._clock()):
                    return tokens.access_token
                refreshed = await self._refresh(tokens)
                return refreshed.access_token if refreshed else None
            if challenge is None:
                return None
            if tokens is not None and tokens.refresh_token:
                refreshed = await self._refresh(tokens)
                if refreshed is not None:
                    return refreshed.access_token
            return (await self._sign_in(challenge)).access_token

    async def _client(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=20.0, follow_redirects=False)
        return self._http

    async def _json(self, url: str) -> dict[str, Any] | None:
        client = await self._client()
        try:
            reply = await client.get(_same_origin_or_https(url))
        except httpx.HTTPError:
            return None
        if reply.status_code != 200:
            return None
        with contextlib.suppress(ValueError):
            value = reply.json()
            if isinstance(value, dict):
                return value
        return None

    async def _authorization_server(self, challenge: str) -> dict[str, Any]:
        found = _RESOURCE_METADATA.search(challenge)
        parts = urlsplit(self._server_url)
        origin = f"{parts.scheme}://{parts.netloc}"
        candidates = [found.group(1)] if found else []
        candidates.append(urljoin(origin, "/.well-known/oauth-protected-resource"))
        issuer: str | None = None
        for url in candidates:
            metadata = await self._json(url)
            servers = metadata.get("authorization_servers") if metadata else None
            if isinstance(servers, list) and servers and isinstance(servers[0], str):
                issuer = servers[0]
                break
        issuer = issuer or origin
        issuer_parts = urlsplit(issuer)
        base = f"{issuer_parts.scheme}://{issuer_parts.netloc}"
        path = issuer_parts.path.rstrip("/")
        for url in (
            f"{base}/.well-known/oauth-authorization-server{path}",
            f"{base}/.well-known/openid-configuration{path}",
            f"{issuer.rstrip('/')}/.well-known/openid-configuration",
        ):
            metadata = await self._json(url)
            if metadata and isinstance(metadata.get("authorization_endpoint"), str):
                return metadata
        raise SignInError("The server did not say where to sign in.")

    async def _register(self, metadata: dict[str, Any], redirect: str) -> str:
        if self._client_id:
            return self._client_id
        endpoint = metadata.get("registration_endpoint")
        if not isinstance(endpoint, str):
            raise SignInError(
                "This server needs a client id: add one in the server's settings."
            )
        client = await self._client()
        try:
            reply = await client.post(
                _same_origin_or_https(endpoint),
                json={
                    "client_name": "Flow",
                    "redirect_uris": [redirect],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none",
                },
            )
        except httpx.HTTPError as exc:
            raise SignInError(
                "The sign-in server could not be reached: "
                f"{str(exc) or type(exc).__name__}"
            ) from exc
        if reply.status_code not in (200, 201):
            raise SignInError(
                f"The server refused to register Flow ({reply.status_code}).",
                status=reply.status_code,
            )
        try:
            body = reply.json()
        except ValueError:
            body = None
        client_id = body.get("client_id") if isinstance(body, dict) else None
        if not isinstance(client_id, str) or not client_id:
            raise SignInError("The server registered Flow without a client id.")
        return client_id

    async def _sign_in(self, challenge: str) -> Tokens:
        metadata = await self._authorization_server(challenge)
        authorize_url = _same_origin_or_https(str(metadata["authorization_endpoint"]))
        token_endpoint = _same_origin_or_https(str(metadata.get("token_endpoint", "")))
        listener = _Callback()
        try:
            await listener.start()
            client_id = await self._register(metadata, listener.redirect_uri)
            verifier, code_challenge = pkce_pair()
            state = secrets.token_urlsafe(24)
            query = {
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": listener.redirect_uri,
                "code_challenge": code_challenge,
                "code_challenge_method": "S256",
                "state": state,
                "resource": self._server_url,
            }
            scope = _SCOPE.search(challenge)
            if scope:
                query["scope"] = scope.group(1)
            opened = self._open_browser(f"{authorize_url}?{urlencode(query)}")
            if opened is False:
                raise SignInError("Flow could not open your browser to sign in.")
            answer = await listener.wait(SIGN_IN_TIMEOUT_S)
        finally:
            await listener.close()
        if answer.get("state") != state:
            raise SignInError("The sign-in answer did not match; try again.")
        if "error" in answer:
            raise SignInError(f"Sign-in was refused: {answer['error'][:200]}")
        code = answer.get("code")
        if not code:
            raise SignInError("The sign-in answer had no code.")
        return await self._exchange(
            token_endpoint,
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": listener.redirect_uri,
                "client_id": client_id,
                "code_verifier": verifier,
                "resource": self._server_url,
            },
            client_id,
        )

    async def _refresh(self, tokens: Tokens) -> Tokens | None:
        if not tokens.refresh_token:
            return None
        try:
            return await self._exchange(
                tokens.token_endpoint,
                {
                    "grant_type": "refresh_token",
                    "refresh_token": tokens.refresh_token,
                    "client_id": tokens.client_id,
                    "resource": self._server_url,
                },
                tokens.client_id,
                previous=tokens,
            )
        except SignInError as exc:
            if exc.status not in _GONE:
                # Offline, or the sign-in server is down: the sign-in may be as
                # good as before, so keep it and say what went wrong.
                raise
            kept = self.kept()
            if kept is not None and kept.access_token != tokens.access_token:
                # Another connection used the refresh token first (it often
                # works once only) and kept what it got.
                return kept
            self.forget()
            return None

    async def _exchange(
        self,
        endpoint: str,
        form: dict[str, str],
        client_id: str,
        *,
        previous: Tokens | None = None,
    ) -> Tokens:
        client = await self._client()
        try:
            reply = await client.post(endpoint, data=form)
        except httpx.HTTPError as exc:
            raise SignInError(
                "The sign-in server could not be reached: "
                f"{str(exc) or type(exc).__name__}"
            ) from exc
        if reply.status_code != 200:
            raise SignInError(
                f"The sign-in server refused ({reply.status_code}).",
                status=reply.status_code,
            )
        try:
            body = reply.json()
        except ValueError as exc:
            raise SignInError("The sign-in server's answer was not JSON.") from exc
        access = body.get("access_token") if isinstance(body, dict) else None
        if not isinstance(access, str) or not access:
            raise SignInError("The sign-in server gave no token.")
        expires_in = body.get("expires_in")
        refresh = body.get("refresh_token")
        tokens = Tokens(
            access_token=access,
            refresh_token=refresh
            if isinstance(refresh, str)
            else (previous.refresh_token if previous else None),
            expires_at=self._clock() + float(expires_in)
            if isinstance(expires_in, int | float)
            else None,
            client_id=client_id,
            token_endpoint=endpoint,
        )
        register_secret(tokens.access_token)
        register_secret(tokens.refresh_token)
        if previous is not None and self.kept() is None:
            # The user removed the server while the refresh was under way: its
            # sign-in is not to come back.
            raise SignInError("This server's sign-in was removed.")
        # A store keeps a value under the reference it was given only when the
        # reference is one of its own kind; otherwise it picks one. Keep using
        # the one it chose, so the tokens are found again.
        try:
            self._reference = self._secrets.put(
                json.dumps(asdict(tokens)), reference=self._reference
            )
        except Exception as exc:
            raise SignInError(
                "Flow could not keep the sign-in in this computer's credential "
                f"store ({type(exc).__name__})."
            ) from None
        return tokens


_PAGE = (
    b"<!doctype html><meta charset=utf-8><title>Flow</title>"
    b"<p style='font:16px system-ui;margin:3em'>%b "
    b"You can close this tab and go back to Flow.</p>"
)
_DONE_PAGE = _PAGE % b"You are signed in."
_NOT_DONE_PAGE = _PAGE % b"Signing in did not finish."


class _Callback:
    """A one-time listener on 127.0.0.1 for the sign-in answer."""

    def __init__(self) -> None:
        self._server: asyncio.Server | None = None
        self._connections: set[asyncio.Task[Any]] = set()
        self._answer: asyncio.Future[dict[str, str]] | None = None
        self.redirect_uri = ""

    async def start(self) -> None:
        self._answer = asyncio.get_running_loop().create_future()
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        port = self._server.sockets[0].getsockname()[1]
        self.redirect_uri = f"http://127.0.0.1:{port}/callback"

    async def wait(self, timeout_s: float) -> dict[str, str]:
        if self._answer is None:
            raise SignInError("The sign-in listener is not running.")
        try:
            async with asyncio.timeout(timeout_s):
                return await self._answer
        except TimeoutError:
            raise SignInError("Signing in took too long; try again.") from None

    async def close(self) -> None:
        server, self._server = self._server, None
        if server is not None:
            await close_listener([server], self._connections)

    async def _handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        task = asyncio.current_task()
        if task is not None:
            self._connections.add(task)
            task.add_done_callback(self._connections.discard)
        try:
            line = await asyncio.wait_for(reader.readline(), 10)
            parts = line.decode("latin-1").split(" ")
            target = urlsplit(parts[1]) if len(parts) >= 2 else None
            if target is None or target.path != "/callback":
                writer.write(b"HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")
                return
            query = {key: values[0] for key, values in parse_qs(target.query).items()}
            signed_in = "code" in query and "error" not in query
            page = _DONE_PAGE if signed_in else _NOT_DONE_PAGE
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                b"Cache-Control: no-store\r\nContent-Length: "
                + str(len(page)).encode()
                + b"\r\nConnection: close\r\n\r\n"
                + page
            )
            if self._answer is not None and not self._answer.done():
                self._answer.set_result(query)
        except (TimeoutError, OSError, UnicodeError):
            return
        finally:
            with contextlib.suppress(OSError):
                await writer.drain()
                writer.close()


def authorizer(client: OAuthClient) -> Callable[[str | None], Awaitable[str | None]]:
    """The ``authorize`` callback HttpTransport takes."""

    return client.token


__all__ = [
    "SIGN_IN_TIMEOUT_S",
    "OAuthClient",
    "SecretKeeper",
    "SignInError",
    "Tokens",
    "authorizer",
    "close_listener",
    "pkce_pair",
]
