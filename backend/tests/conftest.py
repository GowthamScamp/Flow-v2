"""Make the backend package importable when pytest runs from anywhere."""

import atexit
import ipaddress
import os
import shutil
import socket
import sys
import tempfile
from pathlib import Path

import pytest

_BACKEND = Path(__file__).resolve().parents[1]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

# Point the runtime state and sandbox directories at a throwaway location before
# anything imports `app.config`, which snapshots the environment at import time
# (`config = load_config()` at the bottom of that module).
#
# Without this, `DATA_DIR` falls back to `<repo>/data` — the *real* session
# database, settings database, and audit log. Individual tests redirect it, but a
# test that forgets writes into live user data, and a stray `pytest-safety-existing/`
# directory in `data/` was the proof that had already happened at least once. The
# default has to fail safe: a test opts in to a real directory, never out of one.
#
# `setdefault`, so an explicit `DATA_DIR=... pytest` still wins for the rare run
# that genuinely wants to inspect real state.
if not os.getenv("DATA_DIR") or not os.getenv("WORKSPACE_DIR"):
    _SCRATCH = tempfile.mkdtemp(prefix="flow-tests-")
    atexit.register(shutil.rmtree, _SCRATCH, True)
    os.environ.setdefault("DATA_DIR", str(Path(_SCRATCH) / "data"))
    os.environ.setdefault("WORKSPACE_DIR", str(Path(_SCRATCH) / "workspace"))

# `app.config` reads `<repo>/.env` when it is imported. A developer's own keys may
# be in it, and a test that forgets its fake must not find one to use.
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

# Tests that exercise legacy/headless routes opt into the same explicit
# unauthenticated mode used by local development. Auth-specific tests override
# this with a launch token.
os.environ.setdefault("FLOW_ALLOW_NO_AUTH", "1")

# Never start, load or unload a real Ollama from a test: this machine may run
# one, and a preload would read gigabytes into memory behind the suite.
os.environ.setdefault("FLOW_MANAGE_LOCAL_MODELS", "0")

# Nor download research's cross-encoder (about 80 MB): runs rank lexically.
os.environ.setdefault("FLOW_RESEARCH_RERANKER", "0")


# No test reaches the internet, or the Ollama this computer may be running. One did,
# on every run, and nothing said so: the app takes a refused search as an answer.
_OLLAMA_PORT = 11434
_reached: list[str] = []
_real_getaddrinfo = socket.getaddrinfo
_real_connect = socket.socket.connect


def _is_this_computer(host: object) -> bool:
    name = host.decode("ascii", "replace") if isinstance(host, bytes) else host
    if name in (None, "", "localhost", socket.gethostname()):
        return True
    try:
        address = ipaddress.ip_address(str(name).partition("%")[0])
    except ValueError:
        return False
    return address.is_loopback or address.is_unspecified


def _refuse(host: object, port: object = None) -> None:
    """Raise what an offline computer would, and remember who was asked for."""

    if not _is_this_computer(host) or port == _OLLAMA_PORT:
        _reached.append(f"{host!r}, port {port}")
        raise socket.gaierror(socket.EAI_NONAME, "no network in tests (conftest.py)")


def _guarded_getaddrinfo(host, port, *args, **kwargs):
    _refuse(host, port)
    return _real_getaddrinfo(host, port, *args, **kwargs)


def _guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _refuse(address[0], address[1])
    return _real_connect(self, address)


socket.getaddrinfo = _guarded_getaddrinfo
socket.socket.connect = _guarded_connect
if sys.platform == "win32":
    # asyncio on Windows connects without `socket.connect`.
    from asyncio.proactor_events import BaseProactorEventLoop

    _real_sock_connect = BaseProactorEventLoop.sock_connect

    async def _guarded_sock_connect(self, sock, address):
        if sock.family in (socket.AF_INET, socket.AF_INET6):
            _refuse(address[0], address[1])
        return await _real_sock_connect(self, sock, address)

    BaseProactorEventLoop.sock_connect = _guarded_sock_connect


@pytest.fixture(autouse=True)
def tried_to_reach():
    """Fail a test that tried to go out, even when the app coped with the refusal."""

    _reached.clear()
    yield _reached
    tried, _reached[:] = list(_reached), []
    assert not tried, f"this test tried to reach {', '.join(tried)}: use a stand-in"


@pytest.fixture(autouse=True)
def _duckduckgo_without_waiting(monkeypatch):
    """No real backoff or pacing in tests, and no DuckDuckGo block carried from
    one test into the next. Tests of the waiting itself patch over this."""

    from app.search import duckduckgo

    async def no_sleep(seconds: float) -> None:
        del seconds

    class NoPacer:
        async def wait(self, url: str) -> None:
            del url

    monkeypatch.setattr(duckduckgo, "_sleep", no_sleep)
    monkeypatch.setattr(duckduckgo, "_pacer", lambda: NoPacer())
    monkeypatch.setattr(duckduckgo, "_blocked_until", 0.0)


@pytest.fixture
def scripted_headless(monkeypatch):
    """Explicit opt-in for loop/transport tests that need the echo test client.

    Production selection and the missing-provider regression remain untouched.
    """
    from app.llm.mock_client import MockLLMClient

    monkeypatch.setattr("app.agent.factory.build_llm_client", MockLLMClient)
