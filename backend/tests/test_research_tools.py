"""
Research tools: URL validation, HTML→text extraction, note storage, mock search,
save_note, and synthesize scaffolding. No live network — fetch_page's network call
is faked where exercised.
"""

from __future__ import annotations

import pytest

from app.search.mock import MockSearchProvider
from app.search.select import active_search_name, build_search_provider
from app.tools.base import ToolContext
from app.tools.research.extract import UrlError, html_to_text, validate_url
from app.tools.research.notes import NotesStore
from app.tools.research.save_note import SaveNoteTool
from app.tools.research.synthesize import SynthesizeTool
from app.tools.research.web_search import WebSearchTool


# ---- URL validation ---------------------------------------------------------

@pytest.mark.parametrize("url", ["https://example.com", "http://a.b/c?d=e"])
def test_validate_url_accepts_http(url):
    assert validate_url(url).startswith("http")


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x/y", "data:text/html,x", "javascript:1"])
def test_validate_url_rejects_non_http(url):
    with pytest.raises(UrlError):
        validate_url(url)


def test_validate_url_requires_host():
    with pytest.raises(UrlError):
        validate_url("http://")


# ---- HTML -> text -----------------------------------------------------------

def test_html_to_text_strips_tags_scripts_and_keeps_prose():
    html = """
    <html><head><title>My Page</title><style>.x{}</style></head>
    <body>
      <script>var x = 1;</script>
      <h1>Heading</h1>
      <p>First paragraph with <b>bold</b> text.</p>
      <p>Second paragraph.</p>
      <nav>skip me</nav>
    </body></html>
    """
    text, title = html_to_text(html)
    assert title == "My Page"
    assert "Heading" in text
    assert "First paragraph with bold text." in text
    assert "Second paragraph." in text
    assert "var x" not in text  # script dropped
    assert ".x{}" not in text   # style dropped
    assert "skip me" not in text  # nav dropped


def test_html_to_text_decodes_entities():
    text, _ = html_to_text("<p>Tom &amp; Jerry &lt;3</p>")
    assert "Tom & Jerry <3" in text


# ---- notes store ------------------------------------------------------------

def test_notes_store_add_and_sources():
    store = NotesStore()
    store.add("fact one", "https://a.com")
    store.add("fact two", "https://a.com")
    store.add("fact three", "https://b.com")
    assert len(store) == 3
    assert store.unique_sources() == ["https://a.com", "https://b.com"]
    assert store.all()[0].id == 1


# ---- search selection + mock ------------------------------------------------

def test_search_selection_requires_real_provider_by_default(monkeypatch):
    from pathlib import Path

    from app.config import Config
    from app.search.base import UnavailableSearchProvider

    monkeypatch.delenv("SEARXNG_URL", raising=False)
    monkeypatch.delenv("OPEN_FRIDAY_ENABLE_MOCK_SEARCH", raising=False)
    cfg = Config(tavily_api_key=None, workspace_dir=Path("."))
    assert active_search_name(cfg) == "unconfigured"
    assert isinstance(build_search_provider(cfg), UnavailableSearchProvider)

    cfg2 = Config(tavily_api_key="tvly-x", workspace_dir=Path("."))
    assert active_search_name(cfg2) == "tavily"


def test_search_selection_allows_explicit_mock_for_demo(monkeypatch):
    from pathlib import Path

    from app.config import Config

    monkeypatch.setenv("OPEN_FRIDAY_ENABLE_MOCK_SEARCH", "true")
    cfg = Config(tavily_api_key=None, workspace_dir=Path("."))
    assert active_search_name(cfg) == "mock"
    assert isinstance(build_search_provider(cfg), MockSearchProvider)


@pytest.mark.asyncio
async def test_mock_search_returns_labelled_results():
    results = await MockSearchProvider().search("climate policy", max_results=3)
    assert len(results) == 3
    assert all("MOCK" in r.title for r in results)
    assert all(r.url.startswith("https://") for r in results)


# ---- tools ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_web_search_tool_formats_results():
    ctx = ToolContext(search_provider=MockSearchProvider())
    r = await WebSearchTool().execute({"query": "quantum computing", "max_results": 2}, ctx)
    assert r.ok
    assert "1." in r.output and "https://" in r.output


@pytest.mark.asyncio
async def test_save_note_requires_source():
    ctx = ToolContext(notes=NotesStore())
    ok = await SaveNoteTool().execute({"text": "a fact", "source": "https://x.com"}, ctx)
    assert ok.ok and len(ctx.notes) == 1
    bad = await SaveNoteTool().execute({"text": "orphan fact", "source": "  "}, ctx)
    assert not bad.ok and "source is required" in bad.error


@pytest.mark.asyncio
async def test_synthesize_scaffolds_citations():
    store = NotesStore()
    store.add("Earth orbits the Sun.", "https://astro.example/orbit")
    store.add("The Moon orbits Earth.", "https://astro.example/moon")
    store.add("A year is ~365 days.", "https://astro.example/orbit")
    ctx = ToolContext(notes=store)

    r = await SynthesizeTool().execute({}, ctx)
    assert r.ok
    # Sources numbered, notes grouped, source list present.
    assert "[1] https://astro.example/orbit" in r.output
    assert "[2] https://astro.example/moon" in r.output
    assert "Earth orbits the Sun." in r.output
    assert "Source list" in r.output


@pytest.mark.asyncio
async def test_synthesize_empty_is_a_helpful_error():
    ctx = ToolContext(notes=NotesStore())
    r = await SynthesizeTool().execute({}, ctx)
    assert not r.ok and "no notes" in r.error


# ---- fetch_page (network faked) ---------------------------------------------

class _FakeResponse:
    def __init__(self, text, status_code=200, content_type="text/html"):
        self.text = text
        self.status_code = status_code
        self.headers = {"content-type": content_type}


class _FakeAsyncClient:
    """Stands in for httpx.AsyncClient; returns a scripted response."""

    _response: _FakeResponse = _FakeResponse("<html><title>T</title><body><p>Hello world.</p></body></html>")

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, headers=None):
        return type(self)._response


@pytest.mark.asyncio
async def test_fetch_page_extracts_html(monkeypatch):
    from app.tools.research import fetch_page as fp

    _FakeAsyncClient._response = _FakeResponse(
        "<html><title>Doc</title><body><script>x</script><p>Readable prose.</p></body></html>"
    )
    monkeypatch.setattr(fp.httpx, "AsyncClient", _FakeAsyncClient)

    r = await fp.FetchPageTool().execute({"url": "https://example.com/a"}, ToolContext())
    assert r.ok
    assert "# Doc" in r.output
    assert "Readable prose." in r.output
    assert "x" not in r.output.replace("example", "")  # script content gone


@pytest.mark.asyncio
async def test_fetch_page_rejects_bad_url():
    from app.tools.research.fetch_page import FetchPageTool

    r = await FetchPageTool().execute({"url": "file:///etc/passwd"}, ToolContext())
    assert not r.ok and "http/https" in r.error


@pytest.mark.asyncio
async def test_fetch_page_reports_invalid_pdf(monkeypatch):
    from app.tools.research import fetch_page as fp

    _FakeAsyncClient._response = _FakeResponse("<binary>", content_type="application/pdf")
    monkeypatch.setattr(fp.httpx, "AsyncClient", _FakeAsyncClient)
    r = await fp.FetchPageTool().execute({"url": "https://example.com/f.pdf"}, ToolContext())
    assert not r.ok and "could not extract PDF text" in r.error


def test_pdf_extraction_reads_text_and_metadata():
    import io

    from reportlab.pdfgen import canvas
    from app.tools.research import fetch_page as fp

    output = io.BytesIO()
    document = canvas.Canvas(output)
    document.setTitle("Evidence packet")
    document.drawString(72, 760, "Grounded PDF evidence")
    document.save()

    text, title = fp._pdf_to_text(output.getvalue())
    assert "Grounded PDF evidence" in text
    assert title == "Evidence packet"


@pytest.mark.asyncio
async def test_fetch_page_refuses_unsupported_binary(monkeypatch):
    from app.tools.research import fetch_page as fp

    _FakeAsyncClient._response = _FakeResponse("<binary>", content_type="application/zip")
    monkeypatch.setattr(fp.httpx, "AsyncClient", _FakeAsyncClient)
    r = await fp.FetchPageTool().execute({"url": "https://example.com/archive.zip"}, ToolContext())
    assert not r.ok and "unsupported content type" in r.error


@pytest.mark.asyncio
async def test_fetch_source_limit_counts_only_sources_fetched_in_current_run():
    from app.tools.research.fetch_page import FetchPageTool

    notes = NotesStore()
    notes.register_source("https://example.com/prior", "prior-session evidence")
    notes.begin_run()

    async def fetch(url: str):
        return f"evidence from {url}", "text/plain"

    ctx = ToolContext(notes=notes, page_fetcher=fetch, max_sources=1)
    first = await FetchPageTool().execute({"url": "https://example.com/current"}, ctx)
    blocked = await FetchPageTool().execute({"url": "https://example.com/second"}, ctx)
    repeated = await FetchPageTool().execute({"url": "https://example.com/current"}, ctx)

    assert first.ok
    assert not blocked.ok and "source limit reached" in blocked.error
    assert repeated.ok
    assert [source.url for source in notes.run_sources()] == ["https://example.com/current"]
