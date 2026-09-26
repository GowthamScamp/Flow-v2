"""Turning an uploaded file into indexable text.

The only file types accepted are the ones this app can genuinely read: text,
markdown, source code, and PDF through the same hardened extractor the research
tools already use for pages fetched off the open web. A library document is
exactly as untrusted as a fetched one.
"""

from __future__ import annotations

import asyncio

import pytest

from app.rag.ingest import IngestError, extract_text, guess_media_type


def _extract(data: bytes, name: str = "notes.txt", media_type: str | None = None):
    return asyncio.run(extract_text(data, filename=name, media_type=media_type))


def test_plain_text_is_read_as_is():
    assert _extract(b"hello there") == "hello there"


def test_utf8_is_decoded_and_broken_bytes_do_not_crash():
    assert "café" in _extract("café".encode("utf-8"))


def test_a_few_bad_bytes_in_a_real_document_do_not_cost_the_whole_file():
    # The ratio, not the count, decides. A long document with one mangled byte
    # is still a document; the check exists to catch a binary blob, where
    # practically every byte is undecodable.
    document = (b"The quick brown fox jumps over the lazy dog. " * 50) + b"\xff\xfe"

    assert _extract(document).startswith("The quick brown fox")


def test_an_empty_file_is_refused_with_a_reason():
    with pytest.raises(IngestError, match="no readable text"):
        _extract(b"   \n\n  ")


def test_a_binary_file_is_refused_rather_than_indexed_as_mojibake():
    # A PNG decoded with errors="replace" produces thousands of replacement
    # characters, all of which would be embedded and stored as if meaningful.
    png = b"\x89PNG\r\n\x1a\n" + bytes(range(256)) * 8
    with pytest.raises(IngestError, match="does not look like text"):
        _extract(png, name="logo.png")


def test_an_oversized_file_is_refused_before_any_work():
    with pytest.raises(IngestError, match="too large"):
        _extract(b"x" * (20 * 1024 * 1024 + 1))


def test_media_type_is_guessed_from_the_extension():
    assert guess_media_type("notes.md") == "text/markdown"
    assert guess_media_type("report.pdf") == "application/pdf"
    assert guess_media_type("main.py") == "text/x-python"
    assert guess_media_type("mystery") == "text/plain"


def test_a_pdf_goes_through_the_isolated_extractor(monkeypatch):
    """Never a bare PdfReader call in this module.

    fetch_page already runs untrusted PDFs in a bounded, killable subprocess
    with resource limits. A second, weaker path here would be a regression in
    everything but name.
    """

    seen: list[bytes] = []

    async def fake_isolated(body, **kwargs):
        seen.append(body)
        return "extracted page text", "Title From Metadata"

    monkeypatch.setattr(
        "app.tools.research.fetch_page._pdf_to_text_isolated", fake_isolated
    )

    assert _extract(b"%PDF-1.7 fake", name="report.pdf") == "extracted page text"
    assert seen == [b"%PDF-1.7 fake"]


def test_a_pdf_that_yields_nothing_is_refused(monkeypatch):
    async def empty(body, **kwargs):
        return "   ", None

    monkeypatch.setattr("app.tools.research.fetch_page._pdf_to_text_isolated", empty)

    with pytest.raises(IngestError, match="no readable text"):
        _extract(b"%PDF-1.7", name="scan.pdf")


def test_a_pdf_extraction_failure_is_reported_not_swallowed(monkeypatch):
    async def boom(body, **kwargs):
        raise RuntimeError("encrypted PDFs are not supported")

    monkeypatch.setattr("app.tools.research.fetch_page._pdf_to_text_isolated", boom)

    with pytest.raises(IngestError, match="encrypted"):
        _extract(b"%PDF-1.7", name="locked.pdf")
