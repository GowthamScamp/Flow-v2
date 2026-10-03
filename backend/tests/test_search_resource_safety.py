from __future__ import annotations

import asyncio
import io
import json
import os
from typing import Any

import pytest

from app.search.base import SearchError
from app.search.searxng import SearXNGSearchProvider
from app.search.tavily import TavilySearchProvider


class _StreamResponse:
    status_code = 200

    def __init__(
        self, chunks: list[bytes], *, content_length: int | None = None
    ) -> None:
        self._chunks = chunks
        self.read_count = 0
        self.headers = (
            {"content-length": str(content_length)}
            if content_length is not None
            else {}
        )

    async def aiter_bytes(self, *, chunk_size: int | None = None):
        assert chunk_size is not None and chunk_size > 0
        for chunk in self._chunks:
            self.read_count += 1
            yield chunk


class _StreamContext:
    def __init__(self, response: _StreamResponse) -> None:
        self.response = response

    async def __aenter__(self) -> _StreamResponse:
        return self.response

    async def __aexit__(self, *_exc: Any) -> bool:
        return False


class _StreamingClient:
    def __init__(self, response: _StreamResponse) -> None:
        self.response = response
        self.request: tuple[str, str, dict[str, Any]] | None = None

    async def __aenter__(self) -> "_StreamingClient":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    def stream(self, method: str, url: str, **kwargs: Any) -> _StreamContext:
        self.request = (method, url, kwargs)
        return _StreamContext(self.response)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["tavily", "searxng"])
async def test_search_response_stream_is_capped_before_full_download(
    monkeypatch, kind: str
):
    if kind == "tavily":
        from app.search import tavily as module

        provider = TavilySearchProvider("tvly-test")
    else:
        from app.search import searxng as module

        provider = SearXNGSearchProvider("http://127.0.0.1:8080")

    response = _StreamResponse([b"abc", b"def", b"should-not-be-read"])
    client = _StreamingClient(response)
    monkeypatch.setattr(module, "_MAX_RESPONSE_BYTES", 5)
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **_kwargs: client)

    with pytest.raises(SearchError, match="exceeded"):
        await provider.search("bounded evidence")

    assert response.read_count == 2


class _SlowClient:
    async def __aenter__(self) -> "_SlowClient":
        return self

    async def __aexit__(self, *_exc: Any) -> bool:
        return False

    async def post(self, *_args: Any, **_kwargs: Any):
        await asyncio.sleep(60)

    async def get(self, *_args: Any, **_kwargs: Any):
        await asyncio.sleep(60)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["tavily", "searxng"])
async def test_search_total_deadline_stops_slow_trickle_transport(
    monkeypatch, kind: str
):
    if kind == "tavily":
        from app.search import tavily as module

        provider = TavilySearchProvider("tvly-test")
    else:
        from app.search import searxng as module

        provider = SearXNGSearchProvider("http://127.0.0.1:8080")

    provider._timeout_seconds = 0.01
    monkeypatch.setattr(module.httpx, "AsyncClient", lambda **_kwargs: _SlowClient())

    with pytest.raises(SearchError, match="did not complete"):
        await provider.search("slow evidence")


@pytest.mark.asyncio
async def test_search_streaming_success_parses_bounded_json(monkeypatch):
    from app.search import tavily

    body = json.dumps(
        {
            "results": [
                {
                    "title": "Bounded result",
                    "url": "https://example.com/evidence",
                    "content": "Verified evidence",
                }
            ]
        }
    ).encode("utf-8")
    response = _StreamResponse([body[:10], body[10:]], content_length=len(body))
    client = _StreamingClient(response)
    monkeypatch.setattr(tavily.httpx, "AsyncClient", lambda **_kwargs: client)

    results = await TavilySearchProvider("tvly-test").search("evidence")

    assert [(result.title, result.snippet) for result in results] == [
        ("Bounded result", "Verified evidence")
    ]
    assert client.request is not None and client.request[0] == "POST"


@pytest.mark.asyncio
async def test_pdf_extraction_round_trips_through_isolated_worker():
    from reportlab.pdfgen import canvas

    from app.tools.research import fetch_page

    output = io.BytesIO()
    document = canvas.Canvas(output)
    document.setTitle("Isolated evidence")
    document.drawString(72, 760, "Evidence parsed outside the server process")
    document.save()

    try:
        text, title = await fetch_page._pdf_to_text_isolated(
            output.getvalue(), timeout_s=10
        )
    except PermissionError:
        # Some managed Windows CI sandboxes deny named-pipe creation. Production
        # extraction fails closed there; unrestricted Windows and Linux CI still
        # exercise the real spawned worker round trip.
        pytest.skip("managed sandbox does not permit multiprocessing pipes")

    assert "Evidence parsed outside the server process" in text
    assert title == "Isolated evidence"


def test_pdf_worker_removes_launch_provider_search_and_proxy_secrets(monkeypatch):
    from app.tools.research import fetch_page

    class ResultWriter:
        def __init__(self) -> None:
            self.data: bytes | None = None

        def send_bytes(self, value: bytes) -> None:
            self.data = value

        def close(self) -> None:
            return None

    inspected = (
        "OPEN_FRIDAY_AUTH_TOKEN",
        "OPENROUTER_API_KEY",
        "TAVILY_API_KEY",
        "QDRANT_API_KEY",
        "HTTPS_PROXY",
        "OPEN_FRIDAY_SMOKE_USER_DATA",
        "PATH",
    )
    original_environment = dict(os.environ)
    writer = ResultWriter()
    try:
        os.environ.update(
            {
                "OPEN_FRIDAY_AUTH_TOKEN": "launch-secret",
                "OPENROUTER_API_KEY": "provider-secret",
                "TAVILY_API_KEY": "search-secret",
                "QDRANT_API_KEY": "memory-secret",
                "HTTPS_PROXY": "https://user:proxy-secret@example.test",
                "OPEN_FRIDAY_SMOKE_USER_DATA": "application-state",
                "PATH": "safe-runtime-path",
            }
        )
        monkeypatch.setattr(
            fetch_page, "_apply_posix_pdf_limits", lambda _seconds, *_limits: None
        )
        monkeypatch.setattr(
            fetch_page,
            "_pdf_to_text",
            lambda _body, **_limits: (
                json.dumps({name: os.getenv(name) for name in inspected}),
                None,
            ),
        )

        fetch_page._pdf_worker_main(b"untrusted", writer, 1)
    finally:
        # The production target runs in a disposable child; this direct unit
        # test restores the parent test process after exercising the same entry.
        os.environ.clear()
        os.environ.update(original_environment)

    assert writer.data is not None
    payload = json.loads(writer.data)
    observed = json.loads(payload["text"])
    assert observed["PATH"] == "safe-runtime-path"
    assert all(observed[name] is None for name in inspected if name != "PATH")


class _HungProcess:
    pid = 123
    exitcode = None

    def __init__(self) -> None:
        self.alive = False
        self.terminated = False
        self.closed = False

    def start(self) -> None:
        self.alive = True

    def is_alive(self) -> bool:
        return self.alive

    def terminate(self) -> None:
        self.terminated = True
        self.alive = False
        self.exitcode = -15

    def kill(self) -> None:
        self.alive = False
        self.exitcode = -9

    def join(self, timeout: float | None = None) -> None:
        del timeout

    def close(self) -> None:
        self.closed = True


class _HungContext:
    def __init__(self) -> None:
        self.process = _HungProcess()
        self.reader = _EmptyConnection()
        self.writer = _EmptyConnection()

    def Pipe(self, *, duplex: bool):
        assert duplex is False
        return self.reader, self.writer

    def Process(self, **_kwargs: Any) -> _HungProcess:
        return self.process


class _EmptyConnection:
    def __init__(self) -> None:
        self.closed = False

    def poll(self) -> bool:
        return False

    def close(self) -> None:
        self.closed = True


@pytest.mark.asyncio
async def test_pdf_timeout_forcibly_terminates_worker(monkeypatch):
    from app.tools.research import fetch_page

    context = _HungContext()
    monkeypatch.setattr(fetch_page, "_PDF_POLL_INTERVAL_S", 0.001)
    monkeypatch.setattr(fetch_page, "_assign_windows_job", lambda _pid, *_limits: None)

    with pytest.raises(fetch_page.PdfExtractionError, match="exceeded"):
        await fetch_page._run_pdf_worker(
            b"%PDF-1.7",
            timeout_s=0.01,
            process_context=context,
        )

    assert context.process.terminated
    assert context.process.closed
