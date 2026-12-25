"""User documents get their own PDF limits; research keeps the web ones.

Found by ingesting real papers rather than fixtures. Library ingestion reused
the research fetcher's PDF limits, which are sized for hostile pages pulled off
the open web, and two things went wrong with a real document:

* "Attention Is All You Need" (2.1 MB) was refused outright -- "PDF exceeded the
  2000000-byte input limit" -- while the Library panel and the API both promise
  documents up to 20 MB.
* Worse, silently: extraction stopped at 200 pages or 500,000 characters and
  returned what it had, so a long handbook was indexed partially and a question
  about its later chapters came back "not in the library".

Research keeps every one of its limits. A document is refused, with the reason,
when it will not fit -- never indexed in part.
"""

from __future__ import annotations

import asyncio
import io
import os
from types import SimpleNamespace

import httpx
import pytest

from app.attachments import AttachmentError, AttachmentService
from app.memory.db import SessionStore
from app.rag.ingest import (
    DOCUMENT_PDF_LIMITS,
    MAX_DOCUMENT_BYTES,
    MAX_DOCUMENT_CHARS,
    IngestError,
    extract_text,
)
from app.tools.base import ToolContext
from app.tools.research import fetch_page
from app.tools.research.extract import UrlError
from app.tools.research.fetch_page import WEB_PDF_LIMITS, PdfExtractionError, PdfLimits
from app.tools.research.notes import NotesStore


def _pdf(pages: int = 1, *, text: str = "Evidence line", noise_bytes: int = 0) -> bytes:
    """A real PDF. `noise_bytes` of incompressible image data inflates the file."""

    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    output = io.BytesIO()
    document = canvas.Canvas(output)
    for page in range(pages):
        document.drawString(72, 760, f"{text} on page {page + 1}")
        if noise_bytes and page == 0:
            from PIL import Image

            side = int((noise_bytes / 3) ** 0.5) + 1
            image = Image.frombytes("RGB", (side, side), os.urandom(side * side * 3))
            document.drawImage(ImageReader(image), 72, 200, width=300, height=300)
        document.showPage()
    document.save()
    return output.getvalue()


async def _isolated(body: bytes, **kwargs):
    try:
        return await fetch_page._pdf_to_text_isolated(body, **kwargs)
    except PermissionError:
        pytest.skip("managed sandbox does not permit multiprocessing pipes")


def _half_a_pair_pdf() -> bytes:
    """A small PDF whose character map turns its letter A into half of a pair."""

    cmap = (
        b"/CIDInit /ProcSet findresource begin 12 dict begin begincmap\n"
        b"/CMapName /X def /CMapType 2 def\n"
        b"1 begincodespacerange <00> <FF> endcodespacerange\n"
        b"2 beginbfchar <41> <D83D> <42> <0062> endbfchar endcmap end end"
    )
    page = b"BT /F1 24 Tf 72 700 Td (BBAB) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(page), page),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(cmap), cmap),
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, content)
    table = b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    return out + (
        b"xref\n0 7\n0000000000 65535 f \n%s"
        b"trailer << /Size 7 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (table, len(out))
    )


# -- the profiles -----------------------------------------------------------


def test_the_document_profile_matches_what_the_library_promises():
    assert DOCUMENT_PDF_LIMITS.max_input_bytes == MAX_DOCUMENT_BYTES
    assert DOCUMENT_PDF_LIMITS.max_chars == MAX_DOCUMENT_CHARS
    # A partial document must never be indexed as though it were whole.
    assert DOCUMENT_PDF_LIMITS.refuse_truncation is True


def test_research_keeps_its_hardened_web_limits():
    # Loosening these for documents would widen the attack surface for every
    # PDF a model fetches off the web. They must not move.
    assert WEB_PDF_LIMITS.max_input_bytes == 2_000_000
    assert WEB_PDF_LIMITS.max_pages == 200
    assert WEB_PDF_LIMITS.refuse_truncation is False
    assert DOCUMENT_PDF_LIMITS.max_input_bytes > WEB_PDF_LIMITS.max_input_bytes


# -- real worker ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_pdf_over_the_web_limit_is_readable_as_a_document():
    body = _pdf(text="Scaled dot-product attention", noise_bytes=2_600_000)
    assert len(body) > WEB_PDF_LIMITS.max_input_bytes, len(body)

    with pytest.raises(PdfExtractionError, match="input limit"):
        await _isolated(body)

    text, _title = await _isolated(body, limits=DOCUMENT_PDF_LIMITS)
    assert "Scaled dot-product attention" in text


@pytest.mark.asyncio
async def test_a_document_longer_than_the_page_limit_is_refused_not_truncated():
    limits = PdfLimits(**{**DOCUMENT_PDF_LIMITS.__dict__, "max_pages": 3})

    with pytest.raises(PdfExtractionError, match="5 pages") as raised:
        await _isolated(_pdf(pages=5), limits=limits)

    assert "3" in str(raised.value)


@pytest.mark.asyncio
async def test_a_document_with_more_text_than_the_limit_is_refused_not_truncated():
    limits = PdfLimits(**{**DOCUMENT_PDF_LIMITS.__dict__, "max_chars": 40})

    with pytest.raises(PdfExtractionError, match="text"):
        await _isolated(
            _pdf(pages=4, text="A long enough sentence of evidence"), limits=limits
        )


@pytest.mark.asyncio
async def test_half_a_character_pair_in_a_pdf_does_not_end_the_worker():
    text, _title = await _isolated(_half_a_pair_pdf())

    assert text.strip() == "bb\ufffdb"


async def _attach(tmp_path, data: bytes):
    store = SessionStore(tmp_path / "chat.db")
    session_id = await store.create_session("chat")
    files = AttachmentService(store, tmp_path / "attachments")
    try:
        return await files.add(filename="a.pdf", data=data, session_id=session_id)
    except PermissionError:
        pytest.skip("managed sandbox does not permit multiprocessing pipes")


@pytest.mark.asyncio
async def test_a_pdf_with_half_a_character_pair_can_be_attached(tmp_path):
    row = await _attach(tmp_path, _half_a_pair_pdf())

    assert row.meta["has_text"] and row.meta["pages"] == 1


@pytest.mark.asyncio
async def test_a_damaged_pdf_says_that_it_could_not_be_read(tmp_path):
    with pytest.raises(AttachmentError, match="This PDF could not be read") as raised:
        await _attach(tmp_path, b"%PDF-1.4\nnothing that follows is one")

    assert raised.value.code == "attachment_unreadable"


@pytest.mark.parametrize("asked_first", [True, False])
@pytest.mark.asyncio
async def test_a_worker_that_is_gone_is_an_unreadable_pdf(monkeypatch, asked_first):
    """Windows says so as soon as the pipe is asked whether there is an answer."""

    class _Gone:
        exitcode = 0 if asked_first else 3
        pid = 1

        def __init__(self) -> None:
            self.alive = [True, False] if asked_first else [False, False]

        def is_alive(self) -> bool:
            return self.alive.pop(0) if len(self.alive) > 1 else self.alive[0]

        def start(self) -> None:
            return None

        def join(self, _timeout: float | None = None) -> None:
            return None

        def close(self) -> None:
            return None

        def poll(self) -> bool:
            raise BrokenPipeError(109, "The pipe has been ended")

    gone = _Gone()
    context = SimpleNamespace(
        Pipe=lambda *, duplex: (gone, gone), Process=lambda **_kwargs: gone
    )
    monkeypatch.setattr(fetch_page, "_assign_windows_job", lambda *_args: None)

    with pytest.raises(PdfExtractionError) as raised:
        await fetch_page._run_pdf_worker(
            b"%PDF-1.7", timeout_s=5, process_context=context
        )

    expected = "invalid result" if asked_first else "resource limit"
    assert expected in str(raised.value)


@pytest.mark.asyncio
async def test_the_web_profile_still_truncates_quietly_to_bounded_evidence():
    # Research wants a bounded excerpt of a page, not a refusal.
    limits = PdfLimits(**{**WEB_PDF_LIMITS.__dict__, "max_pages": 2})

    text, _title = await _isolated(_pdf(pages=5), limits=limits)

    assert "page 1" in text and "page 2" in text
    assert "page 3" not in text


@pytest.mark.asyncio
async def test_a_document_that_fits_comes_back_whole():
    text, _title = await _isolated(_pdf(pages=6), limits=DOCUMENT_PDF_LIMITS)

    assert all(f"page {n}" in text for n in range(1, 7))


# -- ingestion --------------------------------------------------------------


def test_ingestion_asks_for_the_document_profile(monkeypatch):
    seen: dict = {}

    async def fake(body, **kwargs):
        seen.update(kwargs)
        return "text", None

    monkeypatch.setattr("app.tools.research.fetch_page._pdf_to_text_isolated", fake)

    asyncio.run(extract_text(b"%PDF-1.7", filename="paper.pdf"))

    assert seen.get("limits") is DOCUMENT_PDF_LIMITS


def test_a_text_document_over_the_character_limit_is_refused_with_a_reason():
    # The same ceiling as a PDF, so a document's size limit does not depend on
    # which format it happened to arrive in.
    body = ("word " * (MAX_DOCUMENT_CHARS // 5 + 10)).encode("utf-8")
    assert len(body) <= MAX_DOCUMENT_BYTES

    with pytest.raises(IngestError, match="too long to index"):
        asyncio.run(extract_text(body, filename="notes.txt"))


# -- capacity ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_long_document_parse_does_not_starve_research_fetches(monkeypatch):
    # A 20 MB document can hold an extraction slot for minutes. Research page
    # fetches wait at most a few seconds for a slot, so sharing one pool would
    # turn one upload into "extraction capacity is busy" for every web PDF.
    release = asyncio.Event()

    async def worker(body, *, timeout_s, limits, process_context=None):
        if limits is DOCUMENT_PDF_LIMITS:
            await release.wait()
        return "ok", None

    monkeypatch.setattr(fetch_page, "_run_pdf_worker", worker)

    documents = [
        asyncio.create_task(
            fetch_page._pdf_to_text_isolated(b"%PDF", limits=DOCUMENT_PDF_LIMITS)
        )
        for _ in range(3)
    ]
    await asyncio.sleep(0)

    web = await asyncio.wait_for(fetch_page._pdf_to_text_isolated(b"%PDF"), timeout=2)

    assert web == ("ok", None)
    release.set()
    await asyncio.gather(*documents)


# -- a PDF read by its address ------------------------------------------------


@pytest.fixture
def web(monkeypatch):
    """One address that serves whatever ``body`` is set to."""

    page = SimpleNamespace(body=b"", content_type="application/pdf")
    real = httpx.AsyncClient

    async def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=page.body, headers={"content-type": page.content_type}
        )

    async def public(url: str) -> str:
        return url

    monkeypatch.setattr(
        fetch_page.httpx,
        "AsyncClient",
        lambda **_options: real(transport=httpx.MockTransport(handler)),
    )
    monkeypatch.setattr(fetch_page, "validate_public_destination", public)
    monkeypatch.setattr(fetch_page, "_FETCH_CACHE", {})
    return page


PAPER = "https://papers.example/pdf/2401.1"


async def _read(url: str = PAPER) -> fetch_page.PublicPage:
    try:
        return await fetch_page.read_public_page(url)
    except PermissionError:
        pytest.skip("managed sandbox does not permit multiprocessing pipes")


async def test_a_large_pdf_added_by_its_address_is_read_whole(web):
    # Past both of the web's limits: 2 MB, and 200 pages, after which the rest
    # was left out without a word.
    web.body = _pdf(pages=201, text="Evidence", noise_bytes=3_000_000)
    assert len(web.body) > WEB_PDF_LIMITS.max_input_bytes

    page = await _read()

    assert "Evidence on page 1\n" in page.text and "page 201" in page.text


async def test_a_pdf_past_the_librarys_limits_is_refused_with_the_reason(
    web, monkeypatch
):
    small = PdfLimits(**{**DOCUMENT_PDF_LIMITS.__dict__, "max_pages": 3})
    monkeypatch.setattr("app.rag.ingest.DOCUMENT_PDF_LIMITS", small)
    web.body = _pdf(pages=5)

    with pytest.raises(UrlError, match="could not be read: this PDF has 5 pages"):
        await _read()


async def test_a_page_or_pdf_that_is_too_large_says_so(web, monkeypatch):
    web.body = b"%PDF" + b"x" * (MAX_DOCUMENT_BYTES + 1)
    with pytest.raises(fetch_page.ResponseTooLarge, match="PDF is larger than 20 MB"):
        await _read()

    web.body, web.content_type = b"x" * 2_000_001, "text/html"
    with pytest.raises(fetch_page.ResponseTooLarge, match="page is larger than 2 MB"):
        await _read("https://papers.example/huge")


async def test_only_a_pdf_the_user_named_gets_the_larger_limit(web):
    web.body = _pdf(text="Scaled attention", noise_bytes=2_600_000)

    async def fetch(*named: str):
        fetch_page._FETCH_CACHE.clear()
        context = ToolContext(notes=NotesStore(), user_source_urls=frozenset(named))
        return await fetch_page.FetchPageTool().execute({"url": PAPER}, context)

    found = await fetch()
    assert not found.ok and "this PDF is larger than 2 MB" in (found.error or "")

    chosen = await fetch(PAPER)
    if not chosen.ok and "PermissionError" in (chosen.error or ""):
        pytest.skip("managed sandbox does not permit multiprocessing pipes")
    assert chosen.ok and "Scaled attention" in (chosen.output or "")
