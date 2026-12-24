"""Turn an uploaded file into text the indexer can chunk.

Only file types this app can genuinely read are accepted: text, markdown,
source code, PDF and Word (DOCX). Anything else is refused with a reason rather than
decoded with `errors="replace"` — a PNG run through that produces thousands of
replacement characters, and every one of them would be embedded and stored as
though it meant something.

PDFs go through ``fetch_page``'s existing isolated extractor, not a fresh
``PdfReader`` call. That path already runs untrusted input in a bounded,
killable subprocess with resource limits, and a document a user drops into the
library is exactly as untrusted as a page fetched off the open web.
"""

from __future__ import annotations

import asyncio
import codecs
import io
import os
import zipfile

from ..tools.research.extract import extract_readable
from ..tools.research.fetch_page import PdfLimits

#: Generous for prose, far below the point where chunking becomes the problem.
#: Defined in `limits.py` so the request schema and body limit derive from it.
from .limits import MAX_DOCUMENT_BYTES

#: The most text one document may contribute, whatever format it arrived in.
#: Around 5,000 chunks at the default size -- a long book -- and the ceiling
#: that keeps a single upload's indexing time bounded. A document past it is
#: refused with the reason, never indexed in part.
MAX_DOCUMENT_CHARS = 5_000_000

#: How a user's PDF is extracted. Research's web profile is sized for hostile
#: pages that only need an excerpt: 2 MB, 200 pages, 15 seconds, and quiet
#: truncation. A document the user means to ask about in full gets the
#: library's own size limit, room to parse a long file, a single extraction
#: slot of its own, and a refusal instead of a silent cut.
DOCUMENT_PDF_LIMITS = PdfLimits(
    max_input_bytes=MAX_DOCUMENT_BYTES,
    max_pages=2_000,
    max_chars=MAX_DOCUMENT_CHARS,
    timeout_s=180.0,
    memory_bytes=1024 * 1024 * 1024,
    # UTF-8 is at most 4 bytes a character, plus JSON framing.
    result_bytes=MAX_DOCUMENT_CHARS * 4 + 64 * 1024,
    # A second upload waits for the first rather than failing: the user is
    # watching an "Indexing" state and asked for exactly this.
    queue_timeout_s=240.0,
    refuse_truncation=True,
)

#: Extensions worth reading. Deliberately a list of what works rather than a
#: denylist of what does not: a new binary format should be refused by default.
_TEXT_TYPES: dict[str, str] = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".rst": "text/x-rst",
    ".csv": "text/csv",
    ".json": "application/json",
    ".yaml": "text/yaml",
    ".yml": "text/yaml",
    ".toml": "text/toml",
    ".ini": "text/plain",
    ".cfg": "text/plain",
    ".log": "text/plain",
    ".html": "text/html",
    ".htm": "text/html",
    ".css": "text/css",
    ".py": "text/x-python",
    ".js": "text/javascript",
    ".ts": "text/typescript",
    ".tsx": "text/typescript",
    ".jsx": "text/javascript",
    ".go": "text/x-go",
    ".rs": "text/x-rust",
    ".java": "text/x-java",
    ".c": "text/x-c",
    ".h": "text/x-c",
    ".cpp": "text/x-c++",
    ".cs": "text/x-csharp",
    ".rb": "text/x-ruby",
    ".php": "text/x-php",
    ".sh": "text/x-shellscript",
    ".sql": "text/x-sql",
}

#: Above this share of undecodable bytes, the file is not text in any useful
#: sense. Prose with a few mojibake characters stays readable; a binary blob
#: crosses this immediately.
_MAX_REPLACEMENT_RATIO = 0.05


class IngestError(ValueError):
    """A file cannot be turned into indexable text, with a reason to show."""


DOCX_MEDIA_TYPE = (
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
)
#: A DOCX is a zip; this bounds what its parts may inflate to, so a small
#: upload cannot expand into gigabytes of XML.
_MAX_DOCX_INFLATED_BYTES = 200 * 1024 * 1024


def guess_media_type(filename: str) -> str:
    extension = os.path.splitext(filename or "")[1].lower()
    if extension == ".pdf":
        return "application/pdf"
    if extension == ".docx":
        return DOCX_MEDIA_TYPE
    return _TEXT_TYPES.get(extension, "text/plain")


#: Longest first: UTF-32's mark starts with UTF-16's.
_BYTE_ORDER_MARKS = (
    (codecs.BOM_UTF32_LE, "utf-32"),
    (codecs.BOM_UTF32_BE, "utf-32"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


def decode_text(data: bytes) -> str | None:
    """The text of a file, or None when it is not text.

    UTF-8, or UTF-16 with its byte order mark: what Windows PowerShell's ``>``
    and Notepad's "Unicode" write. Read as UTF-8, such a file came out as
    letters with a NUL between each two, which no search could ever match.
    """

    for mark, codec in _BYTE_ORDER_MARKS:
        if data.startswith(mark):
            try:
                return data.decode(codec)
            except UnicodeDecodeError:
                return None
    if b"\x00" in data[:8_192]:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def docx_text(data: bytes) -> str:
    """Paragraphs and tables of a Word document, in reading order."""

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            inflated = sum(item.file_size for item in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise IngestError("this file is not a valid Word (.docx) document.") from exc
    if inflated > _MAX_DOCX_INFLATED_BYTES:
        raise IngestError("this Word document expands to more than 200 MB of content.")
    from docx import Document
    from docx.table import Table

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise IngestError(f"this Word document could not be read: {exc}") from exc
    parts: list[str] = []
    # In the document's own order, so a table stays under the heading and the
    # sentence that say what it shows.
    for block in document.iter_inner_content():
        if isinstance(block, Table):
            for row in block.rows:
                # A merged cell is given once for every column it spans.
                cells = list(
                    {cell._tc: cell.text.strip() for cell in row.cells}.values()
                )
                if any(cells):
                    parts.append(" | ".join(cells))
            continue
        text = block.text.strip()
        if not text:
            continue
        style = (block.style.name if block.style is not None else "") or ""
        if style.lower().startswith("heading"):
            level = "".join(ch for ch in style if ch in "0123456789") or "2"
            text = "#" * max(1, min(int(level), 6)) + " " + text
        parts.append(text)
    return "\n\n".join(parts)


def _decode(data: bytes) -> str:
    known = decode_text(data)
    if known is not None:
        return known
    if b"\x00" in data[:8_192]:
        raise IngestError(
            "this file does not look like text. Text, Markdown, source code, Word "
            "and PDF can be added to the library."
        )
    text = data.decode("utf-8", errors="replace")
    if text and text.count("�") / len(text) > _MAX_REPLACEMENT_RATIO:
        raise IngestError(
            "this file does not look like text. Text, Markdown, source code, Word "
            "and PDF can be added to the library. If it is text, save it as UTF-8."
        )
    return text


async def extract_text(
    data: bytes,
    *,
    filename: str,
    media_type: str | None = None,
) -> str:
    """Return the indexable text of an uploaded file, or raise ``IngestError``."""

    if len(data) > MAX_DOCUMENT_BYTES:
        raise IngestError(
            f"this file is too large to index "
            f"({len(data) // (1024 * 1024)} MB; the limit is "
            f"{MAX_DOCUMENT_BYTES // (1024 * 1024)} MB)."
        )

    resolved = (media_type or guess_media_type(filename)).lower()
    if resolved == DOCX_MEDIA_TYPE or filename.lower().endswith(".docx"):
        text = await asyncio.to_thread(docx_text, data)
    elif resolved == "application/pdf" or filename.lower().endswith(".pdf"):
        from ..tools.research.fetch_page import _pdf_to_text_isolated

        try:
            text, _title = await _pdf_to_text_isolated(data, limits=DOCUMENT_PDF_LIMITS)
        except IngestError:
            raise
        except Exception as exc:
            # The extractor's message names the actual problem (encrypted,
            # timed out, too large); replacing it with a generic failure would
            # leave the user with nothing to act on.
            raise IngestError(f"this PDF could not be read: {exc}") from exc
    else:
        text = _decode(data)
        if resolved == "text/html":
            # The words of a saved page, not its markup.
            readable = await asyncio.to_thread(extract_readable, text)
            text = readable.text if readable.text.strip() else text

    if len(text) > MAX_DOCUMENT_CHARS:
        raise IngestError(
            f"this document is too long to index in one piece "
            f"({len(text):,} characters; the limit is {MAX_DOCUMENT_CHARS:,}). "
            "Split it into parts and add each one."
        )

    cleaned = text.strip()
    if not cleaned:
        raise IngestError(
            "no readable text was found in this file. A scanned PDF needs OCR "
            "before it can be indexed."
        )
    return cleaned


__all__ = [
    "DOCUMENT_PDF_LIMITS",
    "DOCX_MEDIA_TYPE",
    "MAX_DOCUMENT_BYTES",
    "MAX_DOCUMENT_CHARS",
    "IngestError",
    "decode_text",
    "docx_text",
    "extract_text",
    "guess_media_type",
]
