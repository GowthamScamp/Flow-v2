from __future__ import annotations

from dataclasses import dataclass

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.desktop_control import (
    _is_loopback_peer,
    attach_runtime_server,
    detach_runtime_server,
    router,
)


@dataclass
class _Server:
    should_exit: bool = False


def _application(server: _Server | None = None) -> FastAPI:
    application = FastAPI()
    application.include_router(router)
    if server is not None:
        attach_runtime_server(application, server)
    return application


@pytest.mark.parametrize(
    "host",
    ["127.0.0.1", "::1", "[::1]", "::ffff:127.0.0.1", "localhost"],
)
def test_loopback_peer_accepts_local_addresses(host):
    assert _is_loopback_peer(host)


@pytest.mark.parametrize("host", [None, "", "testclient", "0.0.0.0", "8.8.8.8", "example.com"])
def test_loopback_peer_rejects_non_local_addresses(host):
    assert not _is_loopback_peer(host)


def test_shutdown_requires_valid_launch_token(monkeypatch):
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("OPEN_FRIDAY_ALLOW_NO_AUTH", raising=False)
    server = _Server()
    with TestClient(_application(server), client=("127.0.0.1", 50123)) as client:
        assert client.post("/api/v1/runtime/shutdown").status_code == 401
        assert (
            client.post(
                "/api/v1/runtime/shutdown",
                headers={"Authorization": "Bearer wrong-token"},
            ).status_code
            == 401
        )
    assert server.should_exit is False


def test_shutdown_is_prompt_and_idempotent(monkeypatch):
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    server = _Server()
    headers = {"Authorization": "Bearer launch-token"}
    with TestClient(_application(server), client=("127.0.0.1", 50123)) as client:
        first = client.post("/api/v1/runtime/shutdown", headers=headers)
        second = client.post("/api/v1/runtime/shutdown", headers=headers)

    assert first.status_code == 202
    assert first.json() == {"status": "stopping", "already_stopping": False}
    assert second.status_code == 202
    assert second.json() == {"status": "stopping", "already_stopping": True}
    assert server.should_exit is True


def test_shutdown_rejects_non_loopback_peer(monkeypatch):
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    server = _Server()
    with TestClient(_application(server), client=("203.0.113.10", 50123)) as client:
        response = client.post(
            "/api/v1/runtime/shutdown",
            headers={"Authorization": "Bearer launch-token"},
        )
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "loopback_required"
    assert server.should_exit is False


def test_shutdown_is_unavailable_without_owned_server(monkeypatch):
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    with TestClient(_application(), client=("127.0.0.1", 50123)) as client:
        response = client.post(
            "/api/v1/runtime/shutdown",
            headers={"Authorization": "Bearer launch-token"},
        )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "graceful_shutdown_unavailable"


def test_shutdown_never_inherits_development_no_auth(monkeypatch):
    monkeypatch.delenv("OPEN_FRIDAY_AUTH_TOKEN", raising=False)
    monkeypatch.setenv("OPEN_FRIDAY_ALLOW_NO_AUTH", "1")
    server = _Server()
    with TestClient(_application(server), client=("127.0.0.1", 50123)) as client:
        response = client.post("/api/v1/runtime/shutdown")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "desktop_control_unavailable"
    assert server.should_exit is False


def test_detach_does_not_remove_a_replacement_server():
    application = _application()
    first = _Server()
    replacement = _Server()
    attach_runtime_server(application, first)
    attach_runtime_server(application, replacement)

    detach_runtime_server(application, first)

    assert getattr(application.state, "_open_friday_uvicorn_server") is replacement
