from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.auth import authorize_websocket, load_local_auth, require_http_auth


@pytest.mark.asyncio
async def test_missing_auth_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("OPEN_FRIDAY_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)

    config = load_local_auth()
    assert config.required is True
    with pytest.raises(HTTPException) as raised:
        await require_http_auth(None)
    assert raised.value.status_code == 401


@pytest.mark.asyncio
async def test_no_auth_requires_explicit_development_flag(monkeypatch):
    monkeypatch.delenv("OPEN_FRIDAY_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("OPEN_FRIDAY_ALLOW_NO_AUTH", "1")

    assert load_local_auth().required is False
    await require_http_auth(None)


def test_authenticated_build_ships_without_permissive_cors(monkeypatch):
    """CORS is a dev-server affordance and must not reach the packaged app.

    The desktop is same-origin — the backend serves the page that calls it — so
    it needs no CORS. Registering the any-localhost rule unconditionally meant a
    shipped build let any page on any loopback port read API responses. Auth
    still gated every route, so this widened the surface rather than opening a
    hole; the packaged build simply has no reason to carry it.
    """
    import importlib

    from starlette.middleware.cors import CORSMiddleware

    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)

    import app.main as main_module

    authenticated = importlib.reload(main_module)
    try:
        assert not any(
            m.cls is CORSMiddleware for m in authenticated.app.user_middleware
        ), "a token-authenticated build must not register permissive CORS"
    finally:
        # Other modules hold `app.main.app`; restore the shared instance.
        monkeypatch.undo()
        importlib.reload(main_module)


class _StubWebSocket:
    """The two attributes ``authorize_websocket`` reads off a live socket."""

    def __init__(self, headers: dict[str, str], query_params: dict[str, str]):
        self.headers = headers
        self.query_params = query_params


@pytest.mark.asyncio
async def test_websocket_accepts_the_subprotocol_and_bearer_credentials(monkeypatch):
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)

    by_subprotocol = _StubWebSocket(
        {"sec-websocket-protocol": "friday.v2, friday.auth.launch-token"}, {}
    )
    assert await authorize_websocket(by_subprotocol) == (True, 1000)

    by_header = _StubWebSocket({"authorization": "Bearer launch-token"}, {})
    assert await authorize_websocket(by_header) == (True, 1000)


@pytest.mark.asyncio
async def test_websocket_refuses_a_query_parameter_token(monkeypatch):
    """A correct token in the query string must still be refused.

    The retired ``/ws/chat`` route accepted ``?token=``, and the check outlived
    it: nothing has sent a query token since protocol v2 became the only route.
    Keeping it cost a real property, because a URL is not a private channel. It
    is retained in browser history, sent onward in Referer, and written to proxy
    and access logs, all of which outlive the request that carried it.
    """
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)

    ws = _StubWebSocket({}, {"token": "launch-token"})
    assert await authorize_websocket(ws) == (False, 4401)
