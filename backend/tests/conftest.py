"""Make the backend package importable when pytest runs from anywhere."""

import atexit
import os
import shutil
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

# Tests that exercise legacy/headless routes opt into the same explicit
# unauthenticated mode used by local development. Auth-specific tests override
# this with a launch token.
os.environ.setdefault("FLOW_ALLOW_NO_AUTH", "1")

# Never start, load or unload a real Ollama from a test: this machine may run
# one, and a preload would read gigabytes into memory behind the suite.
os.environ.setdefault("FLOW_MANAGE_LOCAL_MODELS", "0")

# Nor download research's cross-encoder (about 80 MB): runs rank lexically.
os.environ.setdefault("FLOW_RESEARCH_RERANKER", "0")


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
