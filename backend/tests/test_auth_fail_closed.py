from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.auth import load_local_auth, require_http_auth


@pytest.mark.asyncio
async def test_missing_auth_configuration_fails_closed(monkeypatch):
    monkeypatch.delenv("OPEN_FRIDAY_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)

    config = load_local_auth()
    assert config.required is True
    with pytest.raises(HTTPException) as raised:
        await require_http_auth(None, None)
    assert raised.value.status_code == 401


@pytest.mark.asyncio
async def test_no_auth_requires_explicit_development_flag(monkeypatch):
    monkeypatch.delenv("OPEN_FRIDAY_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("OPEN_FRIDAY_ALLOW_NO_AUTH", "1")

    assert load_local_auth().required is False
    await require_http_auth(None, None)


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
