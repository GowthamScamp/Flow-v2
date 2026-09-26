from __future__ import annotations

import socket

import pytest

from app import server


@pytest.mark.parametrize(
    ("host", "family"),
    [
        ("127.0.0.1", socket.AF_INET),
        ("localhost", socket.AF_INET),
        ("::1", socket.AF_INET6),
    ],
)
def test_loopback_hosts_select_their_matching_socket_family(host, family):
    assert server._loopback_socket_family(host) == family


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.0.2.1", "example.invalid"])
def test_non_loopback_hosts_are_rejected(host):
    with pytest.raises(ValueError):
        server._loopback_socket_family(host)


def test_port_zero_binds_before_readiness():
    listener = server._bind_loopback_listener("127.0.0.1", 0)
    try:
        assert listener.family == socket.AF_INET
        assert listener.getsockname()[0] == "127.0.0.1"
        assert listener.getsockname()[1] > 0
    finally:
        listener.close()


def test_ipv6_loopback_binds_when_the_platform_supports_it():
    try:
        listener = server._bind_loopback_listener("::1", 0)
    except OSError as exc:
        pytest.skip(f"IPv6 loopback binding is unavailable: {exc}")
    try:
        assert listener.family == socket.AF_INET6
        assert listener.getsockname()[0] == "::1"
        assert listener.getsockname()[1] > 0
    finally:
        listener.close()


def test_a_failed_bind_closes_the_listener(monkeypatch):
    class FailingSocket:
        def __init__(self, family, kind):
            self.family = family
            self.kind = kind
            self.closed = False

        def setsockopt(self, *_args):
            return None

        def bind(self, _address):
            raise OSError("address already in use")

        def listen(self, _backlog):
            raise AssertionError("listen must not run after bind failure")

        def close(self):
            self.closed = True

    listener = FailingSocket(socket.AF_INET, socket.SOCK_STREAM)
    monkeypatch.setattr(server.socket, "socket", lambda *_args: listener)

    with pytest.raises(OSError, match="address already in use"):
        server._bind_loopback_listener("127.0.0.1", 0)

    assert listener.closed is True
