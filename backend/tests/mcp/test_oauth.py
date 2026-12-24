"""Signing in to a remote MCP server (mcp/oauth.py): discovery, registration,
PKCE, the loopback answer, the token exchange, refresh, and where the tokens
are kept. The sign-in servers are fakes on ``httpx.MockTransport``; the
browser is a fake that answers the loopback listener on 127.0.0.1."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from app.audit import redact_sensitive
from app.mcp import oauth as oauth_module
from app.mcp.oauth import OAuthClient, SignInError, Tokens, authorizer, pkce_pair
from app.settings import MemorySecretStore
from tests.mcp.helpers import guarded

SERVER = "https://mcp.example.com/mcp"
AUTH = "https://auth.example.com"
CHALLENGE = (
    'Bearer resource_metadata="https://mcp.example.com/.well-known/'
    'oauth-protected-resource", scope="mail.read"'
)
REFERENCE = "memory:mcp-oauth-remote"


class _SignInServers:
    """The resource's metadata, the authorization server's metadata, client
    registration and the token endpoint."""

    def __init__(
        self,
        *,
        registration: bool = True,
        authorization_endpoint: str = f"{AUTH}/authorize",
        token_status: int = 200,
    ) -> None:
        self.registration = registration
        self.authorization_endpoint = authorization_endpoint
        self.token_status = token_status
        self.registered: list[dict[str, Any]] = []
        self.token_forms: list[dict[str, str]] = []
        self.issued = 0
        self.offline = False
        #: Runs while a token request is under way.
        self.meanwhile: Callable[[], None] = lambda: None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if url == "https://mcp.example.com/.well-known/oauth-protected-resource":
            return httpx.Response(200, json={"authorization_servers": [AUTH]})
        if url == f"{AUTH}/.well-known/oauth-authorization-server":
            metadata: dict[str, Any] = {
                "issuer": AUTH,
                "authorization_endpoint": self.authorization_endpoint,
                "token_endpoint": f"{AUTH}/token",
            }
            if self.registration:
                metadata["registration_endpoint"] = f"{AUTH}/register"
            return httpx.Response(200, json=metadata)
        if url == f"{AUTH}/register":
            self.registered.append(json.loads(req.content))
            return httpx.Response(201, json={"client_id": "flow-client"})
        if url == f"{AUTH}/token":
            form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
            self.token_forms.append(form)
            if self.offline:
                raise httpx.ConnectError("no network", request=req)
            self.meanwhile()
            if self.token_status != 200:
                return httpx.Response(self.token_status)
            self.issued += 1
            return httpx.Response(
                200,
                json={
                    "access_token": f"access-{self.issued}",
                    "refresh_token": f"refresh-{self.issued}",
                    "expires_in": 3600,
                    "token_type": "Bearer",
                },
            )
        return httpx.Response(404)


class _Browser:
    """Opens the sign-in page: records it, then answers the loopback listener
    as the authorization server's redirect would."""

    def __init__(
        self, answer: Callable[[dict[str, str]], dict[str, str]] | None = None
    ) -> None:
        self.opened: list[str] = []
        self.answer = answer or (lambda q: {"code": "the-code", "state": q["state"]})
        self.replies: list[bytes] = []
        self._tasks: list[asyncio.Task[None]] = []

    def __call__(self, url: str) -> object:
        self.opened.append(url)
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self._tasks.append(asyncio.get_running_loop().create_task(self._go(query)))
        return True

    async def finished(self) -> None:
        """Wait until every page it opened has had its answer."""

        await asyncio.gather(*self._tasks)

    async def _go(self, query: dict[str, str]) -> None:
        redirect = urlsplit(query["redirect_uri"])
        self.replies.append(
            await _get(
                redirect.port or 80, f"/callback?{urlencode(self.answer(query))}"
            )
        )


async def _get(port: int, target: str) -> bytes:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {target} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n".encode())
    await writer.drain()
    reply = await reader.read()
    writer.close()
    return reply


def _client(
    servers: _SignInServers,
    browser: _Browser | None = None,
    *,
    store: MemorySecretStore | None = None,
    client_id: str | None = None,
    now: list[float] | None = None,
) -> tuple[OAuthClient, MemorySecretStore]:
    store = store or MemorySecretStore()
    clock = now or [1_000.0]
    return (
        OAuthClient(
            SERVER,
            secrets_store=store,
            reference=REFERENCE,
            client_id=client_id,
            open_browser=browser or _Browser(),
            http=httpx.AsyncClient(transport=httpx.MockTransport(servers)),
            clock=lambda: clock[0],
        ),
        store,
    )


def test_pkce_is_s256_of_a_long_random_verifier() -> None:
    verifier, challenge = pkce_pair()

    assert 43 <= len(verifier) <= 128
    digest = hashlib.sha256(verifier.encode()).digest()
    assert challenge == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert pkce_pair()[0] != verifier


@pytest.mark.asyncio
@guarded()
async def test_signing_in_discovers_registers_and_exchanges_with_pkce() -> None:
    servers = _SignInServers()
    browser = _Browser()
    client, store = _client(servers, browser)

    token = await authorizer(client)(CHALLENGE)

    assert token == "access-1"
    [opened] = browser.opened
    assert opened.startswith(f"{AUTH}/authorize?")
    query = {k: v[0] for k, v in parse_qs(urlsplit(opened).query).items()}
    assert query["response_type"] == "code"
    assert query["client_id"] == "flow-client"
    assert query["code_challenge_method"] == "S256"
    assert query["resource"] == SERVER and query["scope"] == "mail.read"
    assert query["redirect_uri"].startswith("http://127.0.0.1:")
    assert query["redirect_uri"].endswith("/callback")
    [registered] = servers.registered
    assert registered["redirect_uris"] == [query["redirect_uri"]]
    assert registered["token_endpoint_auth_method"] == "none"
    [form] = servers.token_forms
    assert form["grant_type"] == "authorization_code" and form["code"] == "the-code"
    assert form["resource"] == SERVER and form["client_id"] == "flow-client"
    digest = hashlib.sha256(form["code_verifier"].encode()).digest()
    assert query["code_challenge"] == (
        base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    )
    await browser.finished()
    assert b"You are signed in" in browser.replies[0]
    kept = client.kept()
    assert kept == Tokens(
        "access-1", "refresh-1", 1_000.0 + 3600, "flow-client", (f"{AUTH}/token")
    )
    assert json.loads(store.get(REFERENCE) or "{}")["access_token"] == "access-1"


@pytest.mark.asyncio
@guarded()
async def test_a_kept_token_is_used_without_signing_in_and_refreshed_when_old() -> None:
    servers = _SignInServers()
    now = [1_000.0]
    client, store = _client(servers, now=now)
    await client.token(CHALLENGE)
    browser_opened = len(servers.token_forms)

    assert await client.token(None) == "access-1"
    assert len(servers.token_forms) == browser_opened

    now[0] += 3600
    assert await client.token(None) == "access-2"
    refresh = servers.token_forms[-1]
    assert refresh["grant_type"] == "refresh_token"
    assert refresh["refresh_token"] == "refresh-1" and refresh["resource"] == SERVER
    # A later process finds the refreshed tokens where they were kept.
    later, _ = _client(servers, store=store, now=now)
    assert await later.token(None) == "access-2"


@pytest.mark.asyncio
async def test_before_the_first_request_nothing_kept_means_no_token() -> None:
    servers = _SignInServers()
    browser = _Browser()
    client, _ = _client(servers, browser)

    assert await client.token(None) is None
    assert browser.opened == [] and servers.token_forms == []


@pytest.mark.asyncio
@guarded()
async def test_a_401_with_a_refresh_token_refreshes_before_signing_in() -> None:
    servers = _SignInServers()
    browser = _Browser()
    client, _ = _client(servers, browser)
    await client.token(CHALLENGE)

    assert await client.token(CHALLENGE) == "access-2"
    assert len(browser.opened) == 1
    assert servers.token_forms[-1]["grant_type"] == "refresh_token"


@pytest.mark.asyncio
@guarded()
async def test_a_refused_refresh_forgets_the_tokens() -> None:
    servers = _SignInServers()
    now = [1_000.0]
    client, store = _client(servers, now=now)
    await client.token(CHALLENGE)
    servers.token_status = 400
    now[0] += 7200

    assert await client.token(None) is None
    assert client.kept() is None and store.get(REFERENCE) is None


@pytest.mark.asyncio
@guarded()
async def test_a_reference_the_store_does_not_take_is_replaced_by_its_own() -> None:
    servers = _SignInServers()
    store = MemorySecretStore()
    client = OAuthClient(
        SERVER,
        secrets_store=store,
        reference="keyring:mcp-oauth-remote",
        open_browser=_Browser(),
        http=httpx.AsyncClient(transport=httpx.MockTransport(servers)),
    )

    await client.token(CHALLENGE)

    kept = client.kept()
    assert kept is not None and kept.access_token == "access-1"
    assert await client.token(None) == "access-1"


@pytest.mark.asyncio
@guarded()
async def test_an_answer_with_the_wrong_state_is_refused() -> None:
    browser = _Browser(lambda q: {"code": "c", "state": "forged"})
    client, _ = _client(_SignInServers(), browser)

    with pytest.raises(SignInError, match="did not match"):
        await client.token(CHALLENGE)
    assert client.kept() is None


@pytest.mark.asyncio
@guarded()
async def test_a_refusal_from_the_sign_in_page_is_reported() -> None:
    browser = _Browser(lambda q: {"error": "access_denied", "state": q["state"]})
    client, _ = _client(_SignInServers(), browser)

    with pytest.raises(SignInError, match="access_denied"):
        await client.token(CHALLENGE)


@pytest.mark.asyncio
@guarded()
async def test_a_server_without_registration_needs_a_client_id() -> None:
    servers = _SignInServers(registration=False)
    client, _ = _client(servers)

    with pytest.raises(SignInError, match="client id"):
        await client.token(CHALLENGE)

    given, _ = _client(servers, client_id="my-app")
    assert await given.token(CHALLENGE) == "access-1"
    assert servers.registered == []
    assert servers.token_forms[-1]["client_id"] == "my-app"


@pytest.mark.asyncio
@guarded()
async def test_a_sign_in_page_that_is_not_https_is_refused() -> None:
    servers = _SignInServers(authorization_endpoint="http://auth.example.com/authorize")
    browser = _Browser()
    client, _ = _client(servers, browser)

    with pytest.raises(SignInError, match="https"):
        await client.token(CHALLENGE)
    assert browser.opened == []


@pytest.mark.asyncio
@guarded()
async def test_signing_in_gives_up_after_its_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(oauth_module, "SIGN_IN_TIMEOUT_S", 0.2)
    opened: list[str] = []
    client = OAuthClient(
        SERVER,
        secrets_store=MemorySecretStore(),
        reference=REFERENCE,
        open_browser=opened.append,
        http=httpx.AsyncClient(transport=httpx.MockTransport(_SignInServers())),
    )

    with pytest.raises(SignInError, match="too long"):
        await client.token(CHALLENGE)
    assert len(opened) == 1


@pytest.mark.asyncio
@guarded()
async def test_a_server_that_says_nothing_of_where_to_sign_in_is_refused() -> None:
    def nothing(req: httpx.Request) -> httpx.Response:
        return httpx.Response(404)

    client = OAuthClient(
        SERVER,
        secrets_store=MemorySecretStore(),
        reference=REFERENCE,
        open_browser=_Browser(),
        http=httpx.AsyncClient(transport=httpx.MockTransport(nothing)),
    )

    with pytest.raises(SignInError, match="where to sign in"):
        await client.token("Bearer")


@pytest.mark.asyncio
@guarded()
async def test_the_listener_answers_only_its_callback_path() -> None:
    listener = oauth_module._Callback()
    await listener.start()
    try:
        port = urlsplit(listener.redirect_uri).port
        assert port is not None
        reply = await _get(port, "/elsewhere?code=x")
        assert reply.startswith(b"HTTP/1.1 404")
        reply = await _get(port, "/callback?code=x&state=s")
        assert reply.startswith(b"HTTP/1.1 200") and b"no-store" in reply
        assert await listener.wait(1) == {"code": "x", "state": "s"}
    finally:
        await listener.close()


@pytest.mark.asyncio
@guarded()
async def test_a_spare_connection_does_not_hold_up_the_sign_in() -> None:
    listener = oauth_module._Callback()
    await listener.start()
    port = urlsplit(listener.redirect_uri).port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        await _get(port or 0, "/callback?code=x&state=s")
        started = time.monotonic()
        await listener.close()
        assert time.monotonic() - started < 3
        assert await asyncio.wait_for(reader.read(), 2) == b""
    finally:
        writer.close()


@pytest.mark.asyncio
@guarded()
@pytest.mark.parametrize("how", ["offline", "down"])
async def test_a_refresh_that_could_not_be_made_keeps_the_sign_in(how: str) -> None:
    # A laptop that wakes without a network used to lose every sign-in.
    servers = _SignInServers()
    browser = _Browser()
    now = [1_000.0]
    client, _ = _client(servers, browser, now=now)
    await client.token(CHALLENGE)
    now[0] += 7200
    servers.offline = how == "offline"
    servers.token_status = 503

    for challenge in (None, CHALLENGE):
        with pytest.raises(SignInError, match=r"could not be reached|refused \(503\)"):
            await client.token(challenge)
    assert client.kept() is not None and len(browser.opened) == 1

    servers.offline, servers.token_status = False, 200
    assert await client.token(None) == "access-2"


@pytest.mark.asyncio
@guarded()
async def test_two_connections_that_refresh_at_once_keep_the_one_that_worked() -> None:
    # A refresh token often works once: the second to use it is refused, and
    # used to delete what the first had just been given.
    servers = _SignInServers()
    now = [1_000.0]
    client, store = _client(servers, now=now)
    await client.token(CHALLENGE)
    now[0] += 7200
    winner = Tokens(
        "winner", "refresh-w", now[0] + 3600, "flow-client", f"{AUTH}/token"
    )
    servers.token_status = 400
    servers.meanwhile = lambda: (
        store.put(json.dumps(asdict(winner)), reference=REFERENCE),
        None,
    )[1]

    assert await client.token(None) == "winner"
    assert client.kept() == winner


@pytest.mark.asyncio
@guarded()
async def test_removing_a_server_during_a_refresh_does_not_bring_its_tokens_back() -> (
    None
):
    servers = _SignInServers()
    now = [1_000.0]
    client, store = _client(servers, now=now)
    await client.token(CHALLENGE)
    now[0] += 7200
    servers.meanwhile = lambda: store.delete(REFERENCE)

    with pytest.raises(SignInError, match="removed"):
        await client.token(None)
    assert store.get(REFERENCE) is None


@pytest.mark.asyncio
@guarded()
async def test_a_refusal_does_not_tell_the_user_they_are_signed_in() -> None:
    browser = _Browser(lambda q: {"error": "access_denied", "state": q["state"]})
    client, _ = _client(_SignInServers(), browser)

    with pytest.raises(SignInError, match="access_denied"):
        await client.token(CHALLENGE)
    await browser.finished()
    assert b"You are signed in" not in browser.replies[0]
    assert b"did not finish" in browser.replies[0]


@pytest.mark.asyncio
@guarded()
async def test_a_browser_that_does_not_open_is_said_at_once() -> None:
    client = OAuthClient(
        SERVER,
        secrets_store=MemorySecretStore(),
        reference=REFERENCE,
        open_browser=lambda url: False,
        http=httpx.AsyncClient(transport=httpx.MockTransport(_SignInServers())),
    )

    with pytest.raises(SignInError, match="could not open your browser"):
        await client.token(CHALLENGE)


@pytest.mark.asyncio
@guarded()
async def test_kept_tokens_are_taken_out_of_logs() -> None:
    client, store = _client(_SignInServers())
    store.put(
        json.dumps(
            asdict(Tokens("kept-access-token-1", "kept-refresh-1", None, "c", "t"))
        ),
        reference=REFERENCE,
    )

    assert await client.token(None) == "kept-access-token-1"
    shown = str(redact_sensitive("sent kept-access-token-1 and kept-refresh-1"))
    assert "kept-access" not in shown and "kept-refresh" not in shown
