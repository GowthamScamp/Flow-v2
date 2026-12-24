"""Provider sign-in: PKCE through a loopback listener, kept tokens, refresh.

The browser is simulated: the fake ``open_browser`` checks the sign-in address
and then makes the HTTP GET the provider's redirect would, to the listener on
127.0.0.1. The token endpoint is an ``httpx.MockTransport``.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import socket
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest

from app.connectors import CONNECTORS, connector_auth, sign_in, status
from app.connectors.base import NeedsSetup, NotSignedIn, SignInFailed
from app.connectors.oauth import (
    GOOGLE,
    MICROSOFT,
    SLACK,
    ConnectorAuth,
    LoopbackListener,
    Provider,
    StoredTokens,
    TokenVault,
)
from app.settings.secrets import CompositeSecretStore, MemorySecretStore
from tests.connectors.fakes import (
    CLIENT_ID,
    NEW_TOKEN,
    NOW,
    REFRESH,
    TOKEN,
    Keeper,
    Service,
    form,
    reply,
    tokens,
)


class Browser:
    """Opens nothing: records the sign-in address and answers the redirect."""

    def __init__(self, answer: Callable[[dict[str, str]], Mapping[str, str]]) -> None:
        self._answer = answer
        self.opened: list[dict[str, str]] = []
        self.visits: list[asyncio.Task[httpx.Response]] = []

    def __call__(self, url: str) -> bool:
        parts = urlsplit(url)
        query = {key: values[0] for key, values in parse_qs(parts.query).items()}
        query["_address"] = f"{parts.scheme}://{parts.netloc}{parts.path}"
        self.opened.append(query)
        target = f"{query['redirect_uri']}?{urlencode(self._answer(query))}"
        self.visits.append(asyncio.get_running_loop().create_task(_visit(target)))
        return True

    async def pages(self) -> list[httpx.Response]:
        return [await visit for visit in self.visits]


async def _visit(url: str) -> httpx.Response:
    async with httpx.AsyncClient(timeout=5) as client:
        return await client.get(url)


def _approve(query: dict[str, str]) -> dict[str, str]:
    return {"code": "the-code", "state": query["state"]}


def _auth(
    connector_id: str,
    keeper: Keeper,
    client: httpx.AsyncClient,
    browser: Callable[[str], object],
    *,
    environ: Mapping[str, str] | None = None,
) -> ConnectorAuth:
    return connector_auth(
        connector_id,
        keeper,
        client_id=CLIENT_ID,
        environ=environ or {},
        http=client,
        open_browser=browser,
        clock=lambda: NOW,
    )


def _challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


@pytest.mark.asyncio
async def test_microsoft_sign_in_uses_pkce_and_the_loopback_redirect() -> None:
    keeper = Keeper()
    browser = Browser(_approve)
    service = Service(
        reply(
            {
                "access_token": TOKEN,
                "refresh_token": REFRESH,
                "expires_in": 3600,
                "scope": "Mail.Read",
            }
        )
    )
    async with service.client() as client:
        auth = _auth("outlook", keeper, client, browser)
        await auth.sign_in()
        state = auth.status()
        kept = TokenVault(keeper, "flow.connector.outlook").load()
    page = (await browser.pages())[0]

    opened = browser.opened[0]
    assert opened["_address"] == MICROSOFT.authorize_url
    assert opened["client_id"] == CLIENT_ID
    assert opened["response_type"] == "code"
    assert opened["code_challenge_method"] == "S256"
    assert opened["prompt"] == "select_account"
    assert opened["scope"] == (
        "offline_access User.Read Mail.ReadWrite Mail.Send Calendars.Read"
    )
    redirect = urlsplit(opened["redirect_uri"])
    # As registered with Microsoft, but for the port, which it ignores for
    # localhost only: its form refuses an http address on 127.0.0.1.
    assert opened["redirect_uri"] == f"http://localhost:{redirect.port}"
    sent = form(service.requests[0])
    assert str(service.requests[0].url) == MICROSOFT.token_url
    assert sent["grant_type"] == "authorization_code"
    assert sent["code"] == "the-code"
    assert sent["redirect_uri"] == opened["redirect_uri"]
    assert sent["client_id"] == CLIENT_ID
    assert _challenge(sent["code_verifier"]) == opened["code_challenge"]
    assert "client_secret" not in sent
    assert page.status_code == 200 and "You are signed in" in page.text
    assert state == "signed_in"
    assert kept == StoredTokens(TOKEN, REFRESH, NOW + 3600, CLIENT_ID, "Mail.Read")


@pytest.mark.asyncio
async def test_the_listener_ignores_an_answer_without_the_right_state() -> None:
    listener = LoopbackListener()
    redirect = await listener.start("good-state")
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            forged = await client.get(redirect, params={"code": "x", "state": "bad"})
            elsewhere = await client.get(redirect.replace("/callback", "/other"))
            real = await client.get(
                redirect, params={"code": "c", "state": "good-state"}
            )
        answer = await listener.wait(1)
    finally:
        await listener.close()

    assert forged.status_code == 400
    assert elsewhere.status_code == 404
    assert real.status_code == 200
    assert answer == {"code": "c", "state": "good-state"}


def _has_ipv6_loopback() -> bool:
    try:
        with socket.socket(socket.AF_INET6) as probe:
            probe.bind(("::1", 0))
    except OSError:
        return False
    return True


needs_ipv6 = pytest.mark.skipif(
    not _has_ipv6_loopback(), reason="this computer has no IPv6"
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "address", ["127.0.0.1", pytest.param("[::1]", marks=needs_ipv6)]
)
async def test_a_localhost_answer_arrives_wherever_the_browser_looks(
    address: str,
) -> None:
    listener = LoopbackListener(host="localhost", path="")
    redirect = await listener.start("good-state")
    port = urlsplit(redirect).port
    listening = {
        sock.getsockname()[0] for server in listener._servers for sock in server.sockets
    }
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            base = f"http://{address}:{port}"
            forged = await client.get(f"{base}/?code=x&state=bad")
            elsewhere = await client.get(f"{base}/callback?code=x&state=good-state")
            real = await client.get(f"{base}/?code=c&state=good-state")
        answer = await listener.wait(1)
    finally:
        await listener.close()

    assert redirect == f"http://localhost:{port}"
    assert listening <= {"127.0.0.1", "::1"}
    assert (forged.status_code, elsewhere.status_code) == (400, 404)
    assert real.status_code == 200
    assert answer == {"code": "c", "state": "good-state"}


@needs_ipv6
@pytest.mark.asyncio
async def test_a_port_another_program_has_on_ipv6_is_not_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # The other program would be given the answer when localhost is ::1.
    real_start = asyncio.start_server
    taken: list[socket.socket] = []

    async def start(handle: Any, host: str, port: int) -> asyncio.Server:
        server = await real_start(handle, host, port)
        if host == "127.0.0.1" and not taken:
            other = socket.socket(socket.AF_INET6)
            other.bind(("::1", server.sockets[0].getsockname()[1]))
            other.listen()
            taken.append(other)
        return server

    monkeypatch.setattr(asyncio, "start_server", start)
    listener = LoopbackListener(host="localhost", path="")
    try:
        redirect = await listener.start("good-state")
        ports = {
            sock.getsockname()[1]
            for server in listener._servers
            for sock in server.sockets
        }
        [other] = taken
        assert other.getsockname()[1] not in ports
        assert ports == {urlsplit(redirect).port} and len(listener._servers) == 2
    finally:
        await listener.close()
        for sock in taken:
            sock.close()


@pytest.mark.asyncio
async def test_a_connection_the_browser_leaves_open_does_not_hold_up_the_end() -> None:
    listener = LoopbackListener()
    redirect = await listener.start("good-state")
    port = urlsplit(redirect).port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            page = await client.get(
                redirect, params={"code": "c", "state": "good-state"}
            )
        started = time.monotonic()
        await listener.close()
        took = time.monotonic() - started
        left = await asyncio.wait_for(reader.read(), 2)
    finally:
        writer.close()

    assert page.status_code == 200
    assert took < 3
    assert left == b""


@pytest.mark.asyncio
async def test_a_refused_sign_in_says_why_and_keeps_nothing() -> None:
    keeper = Keeper()
    browser = Browser(lambda q: {"error": "access_denied", "state": q["state"]})
    async with Service().client() as client:
        auth = _auth("outlook", keeper, client, browser)
        with pytest.raises(
            SignInFailed, match=r"did not sign you in \(access_denied\)"
        ):
            await auth.sign_in()
    page = (await browser.pages())[0]

    assert "did not finish" in page.text
    assert keeper.values == {}


@pytest.mark.asyncio
async def test_signing_in_gives_up_after_its_time() -> None:
    keeper = Keeper()
    async with Service().client() as client:
        auth = ConnectorAuth(
            "outlook",
            "Outlook",
            MICROSOFT,
            ("offline_access",),
            keeper,
            client_id=CLIENT_ID,
            http=client,
            open_browser=lambda url: None,
            sign_in_timeout_s=0.05,
        )
        with pytest.raises(SignInFailed, match="took too long"):
            await auth.sign_in()


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port: int = probe.getsockname()[1]
        return port


def _provider_auth(
    connector_id: str,
    provider: Provider,
    scopes: tuple[str, ...],
    keeper: Keeper,
    client: httpx.AsyncClient,
    browser: Callable[[str], object],
    *,
    environ: Mapping[str, str],
    clock: Callable[[], float] = lambda: NOW,
) -> ConnectorAuth:
    """A sign-in for a provider whose connector is not built yet."""

    return ConnectorAuth(
        connector_id,
        connector_id.capitalize(),
        provider,
        scopes,
        keeper,
        client_id=CLIENT_ID,
        environ=environ,
        http=client,
        open_browser=browser,
        clock=clock,
    )


SLACK_SCOPES = ("search:read", "chat:write")
GMAIL_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
)


@pytest.mark.asyncio
async def test_slack_asks_for_user_scopes_on_a_fixed_port_and_keeps_its_token() -> None:
    port = _free_port()
    keeper = Keeper()
    browser = Browser(_approve)
    service = Service(
        reply(
            {
                "ok": True,
                "access_token": "xoxb-bot-token-not-wanted",
                "authed_user": {
                    "id": "U1",
                    "scope": "search:read,chat:write",
                    "access_token": "xoxp-user-token-123456",
                    "token_type": "user",
                },
            }
        )
    )
    environ = {
        "FLOW_SLACK_REDIRECT_PORT": str(port),
        "FLOW_SLACK_CLIENT_SECRET": "slack-secret-123456",
    }
    async with service.client() as client:
        auth = _provider_auth(
            "slack", SLACK, SLACK_SCOPES, keeper, client, browser, environ=environ
        )
        await auth.sign_in()
        kept = TokenVault(keeper, "flow.connector.slack").load()
    await browser.pages()

    opened = browser.opened[0]
    assert opened["_address"] == "https://slack.com/oauth/v2/authorize"
    assert opened["redirect_uri"] == f"http://127.0.0.1:{port}/callback"
    assert "scope" not in opened
    assert opened["user_scope"].split(",")[0] == "search:read"
    sent = form(service.requests[0])
    assert str(service.requests[0].url) == "https://slack.com/api/oauth.v2.access"
    assert sent["client_secret"] == "slack-secret-123456"
    assert "scope" not in sent
    assert kept is not None
    assert kept.access_token == "xoxp-user-token-123456"
    assert kept.refresh_token is None and kept.expires_at is None


@pytest.mark.asyncio
async def test_slack_says_no_with_ok_false_even_on_http_200() -> None:
    browser = Browser(_approve)
    service = Service(reply({"ok": False, "error": "invalid_code"}))
    environ = {"FLOW_SLACK_REDIRECT_PORT": str(_free_port())}
    async with service.client() as client:
        auth = _provider_auth(
            "slack", SLACK, SLACK_SCOPES, Keeper(), client, browser, environ=environ
        )
        with pytest.raises(SignInFailed, match=r"refused the sign-in \(invalid_code\)"):
            await auth.sign_in()
    await browser.pages()


@pytest.mark.asyncio
async def test_google_asks_for_offline_access_and_keeps_the_old_refresh_token() -> None:
    browser = Browser(_approve)
    keeper = Keeper()
    service = Service(
        reply({"access_token": TOKEN, "refresh_token": REFRESH, "expires_in": 3599}),
        reply({"access_token": NEW_TOKEN, "expires_in": 3599}),
    )
    clock = [NOW]
    async with service.client() as client:
        auth = _provider_auth(
            "gmail",
            GOOGLE,
            GMAIL_SCOPES,
            keeper,
            client,
            browser,
            environ={"FLOW_GOOGLE_CLIENT_SECRET": "google-desktop-secret"},
            clock=lambda: clock[0],
        )
        await auth.sign_in()
        clock[0] += 3_600
        token = await auth.access_token()
        kept = TokenVault(keeper, "flow.connector.gmail").load()
    await browser.pages()

    opened = browser.opened[0]
    assert opened["_address"] == GOOGLE.authorize_url
    assert (opened["access_type"], opened["prompt"]) == ("offline", "consent")
    assert opened["scope"] == (
        "https://www.googleapis.com/auth/gmail.readonly "
        "https://www.googleapis.com/auth/gmail.compose"
    )
    exchange, refresh = (form(request) for request in service.requests)
    assert exchange["client_secret"] == "google-desktop-secret"
    assert refresh == {
        "grant_type": "refresh_token",
        "refresh_token": REFRESH,
        "client_id": CLIENT_ID,
        "client_secret": "google-desktop-secret",
    }
    assert token == NEW_TOKEN
    assert kept is not None and kept.refresh_token == REFRESH


@pytest.mark.parametrize(
    ("connector_id", "variable", "provider"),
    [
        ("outlook", "FLOW_MS_CLIENT_ID", "Microsoft"),
        ("teams", "FLOW_MS_CLIENT_ID", "Microsoft"),
        ("slack", "FLOW_SLACK_CLIENT_ID", "Slack"),
        ("gmail", "FLOW_GOOGLE_CLIENT_ID", "Google"),
    ],
)
def test_a_missing_client_id_says_the_connector_needs_setup(
    connector_id: str, variable: str, provider: str
) -> None:
    if connector_id not in CONNECTORS:
        pytest.skip(f"{connector_id} is not built yet")
    auth = connector_auth(connector_id, Keeper(), environ={})

    with pytest.raises(NeedsSetup) as caught:
        auth.client_id()

    name = CONNECTORS[connector_id].name
    assert str(caught.value).startswith(
        f"{name} needs setup: Flow has no {provider} app id yet."
    )
    assert variable in str(caught.value)
    assert auth.status() == "needs_setup"
    assert CONNECTORS[connector_id].client_id_env == variable


def test_the_client_id_comes_from_the_environment_when_none_is_given() -> None:
    auth = connector_auth("outlook", Keeper(), environ={"FLOW_MS_CLIENT_ID": " abc "})

    assert auth.client_id() == "abc"
    assert auth.status() == "signed_out"


@pytest.mark.asyncio
async def test_the_module_sign_in_needs_setup_without_an_app_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("FLOW_MS_CLIENT_ID", raising=False)
    opened: list[str] = []

    with pytest.raises(NeedsSetup, match="FLOW_MS_CLIENT_ID"):
        await sign_in("outlook", Keeper(), open_browser=opened.append)

    assert opened == []
    assert status("outlook", Keeper(), client_id="x").state == "signed_out"


@pytest.mark.asyncio
async def test_a_refresh_after_a_401_uses_a_token_another_call_already_got() -> None:
    keeper = Keeper()
    TokenVault(keeper, "flow.connector.outlook").save(tokens(access_token=NEW_TOKEN))
    async with Service().client() as client:
        auth = _auth("outlook", keeper, client, Browser(_approve))
        token = await auth.refresh(TOKEN)

    assert token == NEW_TOKEN


@pytest.mark.asyncio
async def test_a_token_without_a_refresh_token_ends_the_sign_in_when_it_expires() -> (
    None
):
    keeper = Keeper()
    TokenVault(keeper, "flow.connector.outlook").save(
        tokens(refresh_token=None, expires_at=NOW - 1)
    )
    async with Service().client() as client:
        auth = _auth("outlook", keeper, client, Browser(_approve))
        with pytest.raises(NotSignedIn, match="Sign in to Outlook in Settings"):
            await auth.access_token()

    assert keeper.values == {}


@pytest.mark.asyncio
async def test_a_token_server_outage_keeps_the_sign_in() -> None:
    keeper = Keeper()
    TokenVault(keeper, "flow.connector.outlook").save(tokens(expires_at=NOW - 1))
    async with Service(reply({"error": "temporarily_unavailable"}, 503)).client() as (
        client
    ):
        auth = _auth("outlook", keeper, client, Browser(_approve))
        with pytest.raises(Exception, match="refused the sign-in") as caught:
            await auth.access_token()

    assert not isinstance(caught.value, NotSignedIn)
    assert auth.status() == "signed_in"


# ---- where tokens are kept ------------------------------------------------------


def test_long_tokens_are_kept_in_pieces_windows_can_hold() -> None:
    keeper = Keeper()
    vault = TokenVault(keeper, "flow.connector.outlook")
    long = tokens(access_token="a" * 3_000, refresh_token="r" * 1_800)

    vault.save(long)

    pieces = [ref for ref in keeper.values if ref != "keyring:flow.connector.outlook"]
    assert keeper.values["keyring:flow.connector.outlook"] == f"v1:{len(pieces)}"
    assert len(pieces) >= 5
    # Windows Credential Manager holds 2,560 bytes of UTF-16 a credential.
    assert all(
        len(value.encode("utf-16-le")) <= 2_560 for value in keeper.values.values()
    )
    assert all(value == value.strip() for value in keeper.values.values())
    assert vault.load() == long

    vault.save(tokens())
    assert len(keeper.values) == 2
    assert vault.load() == tokens()

    vault.clear()
    assert keeper.values == {}
    assert vault.load() is None


@pytest.mark.parametrize(
    "store",
    [MemorySecretStore, lambda: CompositeSecretStore(keyring_store=None)],
)
def test_a_store_without_a_credential_manager_keeps_them_in_memory(
    store: Callable[[], MemorySecretStore | CompositeSecretStore],
) -> None:
    kept = store()
    vault = TokenVault(kept, "flow.connector.outlook")

    vault.save(tokens())

    assert vault.load() == tokens()
    # A new vault (another server start) finds them too.
    assert TokenVault(kept, "flow.connector.outlook").load() == tokens()
    TokenVault(kept, "flow.connector.outlook").clear()
    assert vault.load() is None


@pytest.mark.asyncio
async def test_signing_out_during_a_refresh_stays_signed_out() -> None:
    keeper = Keeper()
    vault = TokenVault(keeper, "flow.connector.outlook")
    vault.save(tokens(expires_at=NOW - 1))

    def refreshed(request: httpx.Request) -> httpx.Response:
        vault.clear()  # The user chose Sign out while this was under way.
        return reply({"access_token": NEW_TOKEN, "refresh_token": REFRESH})

    async with Service(refreshed).client() as client:
        auth = _auth("outlook", keeper, client, Browser(_approve))
        with pytest.raises(NotSignedIn):
            await auth.access_token()

    assert keeper.values == {}


@pytest.mark.asyncio
async def test_only_a_get_can_answer_a_sign_in() -> None:
    listener = LoopbackListener()
    redirect = await listener.start("good-state")
    answer = {"code": "c", "state": "good-state"}
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            posted = await client.post(redirect, params=answer)
            with pytest.raises(SignInFailed, match="took too long"):
                await listener.wait(0.05)
    finally:
        await listener.close()

    assert posted.status_code == 405


@pytest.mark.asyncio
async def test_a_browser_that_does_not_open_is_said_at_once() -> None:
    keeper = Keeper()
    async with Service().client() as client:
        auth = _auth("outlook", keeper, client, lambda url: False)
        with pytest.raises(SignInFailed, match="could not open your browser"):
            await asyncio.wait_for(auth.sign_in(), 5)

    assert keeper.values == {}


@pytest.mark.asyncio
async def test_an_answer_without_a_code_keeps_nothing_and_says_so() -> None:
    keeper = Keeper()
    browser = Browser(lambda q: {"state": q["state"]})
    service = Service()
    async with service.client() as client:
        auth = _auth("outlook", keeper, client, browser)
        with pytest.raises(SignInFailed, match="no sign-in code"):
            await auth.sign_in()
    [page] = await browser.pages()

    assert "did not finish" in page.text
    assert keeper.values == {} and service.requests == []


def test_a_sign_in_with_a_piece_missing_is_signed_out_not_half_read() -> None:
    keeper = Keeper()
    vault = TokenVault(keeper, "flow.connector.outlook")
    vault.save(tokens(access_token="a" * 3_000))
    del keeper.values["keyring:flow.connector.outlook.1"]

    assert vault.load() is None
    assert status("outlook", keeper, client_id=CLIENT_ID).state == "signed_out"
    # Signing in again replaces what is left of it.
    vault.save(tokens())
    assert vault.load() == tokens() and len(keeper.values) == 2
