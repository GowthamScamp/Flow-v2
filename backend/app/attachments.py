"""Files attached to a prompt: images, PDFs and text or code.

A file is checked by its *content*, never by its name or the type the browser
claims: an image must start with an image signature, a PDF with ``%PDF-``, and
anything else must decode as text. Bytes are stored once per content hash under
``<DATA_DIR>/attachments``; the database row ties a file to its conversation
(or project), and a prompt refers to it as ``attachment:<id>``.

What a model receives depends on what it can read:

* images as image parts for a vision model, otherwise a one-line note;
* PDFs as document parts when the model reads PDFs natively (and the file fits
  the provider's page and size limits), otherwise the text extracted by the
  isolated PDF worker;
* text and code inline, fenced, with the file name.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import math
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal

from .agent.content import (
    TOOL_IMAGE_NOT_SENT,
    TOOL_IMAGE_NOTE,
    ContentPart,
    DocumentPart,
    ImagePart,
    TextPart,
)
from .agent.events import ChatMessage
from .file_security import ensure_private_directory, ensure_private_file
from .memory.catalog import AttachmentRow
from .memory.db import SessionStore
from .rag.ingest import IngestError, decode_text
from .tools.research.fetch_page import (
    PdfExtractionError,
    PdfLimits,
    pdf_extract_isolated,
)

AttachmentKind = Literal["image", "pdf", "text"]
ResolveMessages = Callable[[list[ChatMessage]], Awaitable[list[ChatMessage]]]

MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_PDF_BYTES = 32 * 1024 * 1024
MAX_TEXT_BYTES = 1024 * 1024
#: Native PDF input: models that read PDFs commonly accept at most 100 pages,
#: and the request body (base64) must stay under the content-part limit.
MAX_NATIVE_PDF_PAGES = 100
MAX_NATIVE_PDF_BYTES = 20 * 1024 * 1024
MAX_ATTACHMENTS_PER_PROMPT = 10
#: Extracted PDF text passed to a model that cannot read the PDF itself.
MAX_FALLBACK_TEXT_CHARS = 200_000
#: Shared project files added to every conversation in the project.
MAX_PROJECT_CONTEXT_CHARS = 60_000
REFERENCE_PREFIX = "attachment:"

ATTACHMENT_PDF_LIMITS = PdfLimits(
    max_input_bytes=MAX_PDF_BYTES,
    max_pages=2_000,
    max_chars=2_000_000,
    timeout_s=120.0,
    memory_bytes=1024 * 1024 * 1024,
    result_bytes=2_000_000 * 4 + 64 * 1024,
    queue_timeout_s=120.0,
    refuse_truncation=False,
)

_IMAGE_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
)


class AttachmentError(ValueError):
    """A file cannot be attached; ``code`` names why and the message says how."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _mb(size: int) -> str:
    return f"{size / (1024 * 1024):.0f} MB"


def sniff(data: bytes) -> tuple[AttachmentKind, str]:
    """Classify a file by its bytes alone."""

    for signature, media_type in _IMAGE_SIGNATURES:
        if data.startswith(signature):
            return "image", media_type
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image", "image/webp"
    if data.startswith(b"%PDF-"):
        return "pdf", "application/pdf"
    if decode_text(data) is None:
        raise AttachmentError(
            "attachment_unsupported_type",
            "This file type can't be attached. Attach images (PNG, JPEG, GIF, "
            "WebP), PDFs, or text and code files."
            if b"\x00" in data[:8_192]
            else "This file is not UTF-8 text, an image or a PDF, so it can't be "
            "attached. If it is text, save it as UTF-8 and attach it again.",
        )
    return "text", "text/plain"


def _fenced(text: str) -> str:
    """``text`` between backticks it does not itself contain, so a Markdown
    file with code samples stays one block."""

    longest = max((len(run) for run in re.findall(r"`{3,}", text)), default=2)
    fence = "`" * (longest + 1)
    return f"{fence}\n{text}\n{fence}"


#: When each file's bytes were last stored, or infinity while they are: a file
#: is written before the row that refers to it, and clearing out unreferenced
#: files in between (the user removed another attachment) deleted it.
_stored_at: dict[str, float] = {}


def _check_size(kind: AttachmentKind, size: int) -> None:
    limit = {"image": MAX_IMAGE_BYTES, "pdf": MAX_PDF_BYTES, "text": MAX_TEXT_BYTES}[
        kind
    ]
    if size > limit:
        noun = {"image": "Images", "pdf": "PDFs", "text": "Text files"}[kind]
        raise AttachmentError(
            "attachment_too_large",
            f"{noun} can be at most {_mb(limit)}; this one is {_mb(size)}.",
        )
    if size == 0:
        raise AttachmentError("attachment_empty", "This file is empty.")


class AttachmentService:
    def __init__(self, store: SessionStore, root: Path) -> None:
        self._store = store
        self._root = root

    def _blob(self, sha256: str) -> Path:
        return self._root / sha256[:2] / sha256

    def _text_sidecar(self, sha256: str) -> Path:
        return self._root / sha256[:2] / f"{sha256}.txt"

    def _write(self, path: Path, data: bytes) -> None:
        ensure_private_directory(path.parent)
        if path.exists():
            return
        partial = path.with_name(path.name + f".{uuid.uuid4().hex}.part")
        partial.write_bytes(data)
        ensure_private_file(partial)
        partial.replace(path)

    async def add(
        self,
        *,
        filename: str,
        data: bytes,
        session_id: str | None = None,
        project_id: str | None = None,
    ) -> AttachmentRow:
        if session_id is None and project_id is None:
            raise AttachmentError(
                "attachment_unowned",
                "An attachment belongs to a task, a session or a project.",
            )
        kind, media_type = sniff(data)
        _check_size(kind, len(data))
        if kind == "text":
            # Kept as plain UTF-8, whatever it came as: everything that reads
            # it later reads UTF-8.
            data = (decode_text(data) or "").encode("utf-8")
        sha256 = hashlib.sha256(data).hexdigest()
        _stored_at[sha256] = math.inf
        try:
            return await self._add(
                filename=filename,
                data=data,
                sha256=sha256,
                kind=kind,
                media_type=media_type,
                session_id=session_id,
                project_id=project_id,
            )
        finally:
            _stored_at[sha256] = time.monotonic()

    async def _add(
        self,
        *,
        filename: str,
        data: bytes,
        sha256: str,
        kind: AttachmentKind,
        media_type: str,
        session_id: str | None,
        project_id: str | None,
    ) -> AttachmentRow:
        meta: dict[str, object] = {}
        if kind == "pdf":
            try:
                text, title, pages = await pdf_extract_isolated(
                    data, limits=ATTACHMENT_PDF_LIMITS
                )
            except (IngestError, PdfExtractionError, ValueError, RuntimeError) as exc:
                raise AttachmentError(
                    "attachment_unreadable", f"This PDF could not be read: {exc}"
                ) from exc
            meta = {
                "pages": pages,
                "title": title,
                "preview": text[:400],
                "has_text": bool(text.strip()),
            }
            await asyncio.to_thread(
                self._write, self._text_sidecar(sha256), text.encode("utf-8")
            )
        elif kind == "text":
            text = data.decode("utf-8")
            meta = {"preview": text[:400], "lines": text.count("\n") + 1}
        await asyncio.to_thread(self._write, self._blob(sha256), data)
        row = AttachmentRow(
            id=uuid.uuid4().hex,
            session_id=session_id,
            project_id=project_id,
            filename=Path(filename).name[:255] or "attachment",
            media_type=media_type,
            kind=kind,
            byte_size=len(data),
            sha256=sha256,
            created_at=time.time(),
            meta=meta,
        )
        await self._store.add_attachment(row)
        return row

    def image_store(self, session_id: str) -> Callable[[bytes, str], Awaitable[str]]:
        """ToolContext.store_image for one conversation: keeps an image a tool
        made (a screenshot) as an attachment of it, and returns the id."""

        async def store(data: bytes, media_type: str) -> str:
            kind, sniffed = sniff(data)
            if kind != "image":
                raise AttachmentError(
                    "attachment_unsupported",
                    f"A tool's image must be an image, not {media_type}.",
                )
            extension = {"image/jpeg": "jpg"}.get(sniffed, sniffed.split("/")[-1])
            row = await self.add(
                filename=f"screenshot.{extension}", data=data, session_id=session_id
            )
            return row.id

        return store

    async def read(self, row: AttachmentRow) -> bytes:
        return await asyncio.to_thread(self._blob(row.sha256).read_bytes)

    async def text_of(self, row: AttachmentRow) -> str:
        """A file's text, for research to quote: the file itself, a PDF's
        extracted text, or nothing for an image or a PDF without text."""

        if row.kind == "text":
            try:
                return (await self.read(row)).decode("utf-8", errors="replace")
            except FileNotFoundError:
                return ""
        if row.kind != "pdf":
            return ""
        sidecar = self._text_sidecar(row.sha256)

        def read_text() -> str:
            try:
                return sidecar.read_text(encoding="utf-8")
            except FileNotFoundError:
                return ""

        return await asyncio.to_thread(read_text)

    async def prompt_parts(
        self, text: str, attachment_ids: list[str], *, session_id: str
    ) -> list[ContentPart]:
        """A prompt as stored: its text plus a reference per attached file."""

        if len(attachment_ids) > MAX_ATTACHMENTS_PER_PROMPT:
            raise AttachmentError(
                "attachment_limit",
                f"Attach at most {MAX_ATTACHMENTS_PER_PROMPT} files to one message.",
            )
        parts: list[ContentPart] = [TextPart(text=text)]
        for attachment_id in attachment_ids:
            row = await self._store.attachment(attachment_id)
            if row is None or row.session_id != session_id:
                raise AttachmentError(
                    "attachment_not_found",
                    "An attached file is no longer available; attach it again.",
                )
            reference = REFERENCE_PREFIX + row.id
            if row.kind == "image":
                parts.append(
                    ImagePart(path=reference, media_type=_image_type(row.media_type))
                )
            elif row.kind == "pdf":
                parts.append(DocumentPart(path=reference, filename=_pdf_name(row)))
            else:
                # Text has no binary form: a reference in a text part, resolved
                # to the file's contents at request time.
                parts.append(TextPart(text=f"{reference}\n{row.filename}"))
        return parts

    def resolver(
        self,
        *,
        vision: bool | None,
        pdf: bool | None,
        may_send_screens: Callable[[], Awaitable[bool]],
    ) -> ResolveMessages:
        """Turn references into request content for a model with these abilities.

        ``may_send_screens`` is asked for every request that would carry a
        picture a tool took, new or from an older turn, so an answer that
        changes mid-task holds from the next request on.
        """

        cache: dict[tuple[str, bool], list[ContentPart]] = {}

        async def resolve_part(
            part: ContentPart, *, tool: bool, screens: bool
        ) -> list[ContentPart]:
            if tool and isinstance(part, ImagePart) and not screens:
                # Before the cache, which may hold it from when it was allowed.
                note = TOOL_IMAGE_NOTE if vision is False else TOOL_IMAGE_NOT_SENT
                return [TextPart(text=note)]
            reference = _reference(part)
            if reference is None:
                return [part]
            key = (reference, tool)
            if key in cache:
                return cache[key]
            row = await self._store.attachment(reference.removeprefix(REFERENCE_PREFIX))
            if row is None:
                resolved: list[ContentPart] = [
                    TextPart(text="[An attached file is no longer available.]")
                ]
            elif tool and row.kind == "image":
                resolved = await self._tool_image(row, vision=vision)
            else:
                resolved = await self._resolve_row(row, vision=vision, pdf=pdf)
            cache[key] = resolved
            return resolved

        async def resolve(messages: list[ChatMessage]) -> list[ChatMessage]:
            out: list[ChatMessage] = []
            screens = not any(map(_has_screen, messages)) or await may_send_screens()
            for message in messages:
                if not isinstance(message.content, list) or not (
                    _has_screen(message)
                    or any(_reference(part) for part in message.content)
                ):
                    out.append(message)
                    continue
                content: list[ContentPart] = []
                for part in message.content:
                    content.extend(
                        await resolve_part(
                            part, tool=message.role == "tool", screens=screens
                        )
                    )
                out.append(replace(message, content=content))
            return out

        return resolve

    async def _tool_image(
        self, row: AttachmentRow, *, vision: bool | None
    ) -> list[ContentPart]:
        """An image a tool made (a screenshot): the image alone, since the tool's
        text says what it shows, or a note for a model that cannot see images."""

        if vision is False:
            return [TextPart(text=TOOL_IMAGE_NOTE)]
        if not await asyncio.to_thread(self._blob(row.sha256).is_file):
            return [TextPart(text="[This picture is no longer on this computer.]")]
        data = base64.b64encode(await self.read(row)).decode("ascii")
        return [ImagePart(data=data, media_type=_image_type(row.media_type))]

    async def _resolve_row(
        self, row: AttachmentRow, *, vision: bool | None, pdf: bool | None
    ) -> list[ContentPart]:
        label = f"Attached file: {row.filename}"
        if not await asyncio.to_thread(self._blob(row.sha256).is_file):
            # Said to the model: raised, it ended every later turn of the task.
            return [TextPart(text=f"[{label} is no longer on this computer.]")]
        if row.kind == "image":
            if vision is False:
                return [
                    TextPart(
                        text=f"[{label} is an image; this model cannot see images.]"
                    )
                ]
            data = base64.b64encode(await self.read(row)).decode("ascii")
            return [
                TextPart(text=label),
                ImagePart(data=data, media_type=_image_type(row.media_type)),
            ]
        if row.kind == "pdf":
            pages = row.meta.get("pages")
            native = (
                pdf is True
                and row.byte_size <= MAX_NATIVE_PDF_BYTES
                and isinstance(pages, int)
                and pages <= MAX_NATIVE_PDF_PAGES
            )
            if native:
                data = base64.b64encode(await self.read(row)).decode("ascii")
                return [DocumentPart(data=data, filename=_pdf_name(row))]
            sidecar = self._text_sidecar(row.sha256)
            text = (
                await asyncio.to_thread(sidecar.read_text, encoding="utf-8")
                if sidecar.exists()
                else ""
            )
            if not text.strip():
                return [
                    TextPart(
                        text=f"[{label} is a PDF with no extractable text "
                        "(it may be scanned).]"
                    )
                ]
            clipped = text[:MAX_FALLBACK_TEXT_CHARS]
            note = "" if len(text) <= len(clipped) else "\n[Text truncated.]"
            return [
                TextPart(text=f"{label} (text extracted from PDF):\n{clipped}{note}")
            ]
        content = await self.text_of(row)
        return [TextPart(text=f"{label}\n{_fenced(content)}")]

    async def project_context(
        self, project_id: str, *, max_chars: int = MAX_PROJECT_CONTEXT_CHARS
    ) -> str:
        """A project's shared files as text for its conversations' instructions.

        Text and PDF text are included in upload order until the budget is
        spent; images are named, since instructions cannot carry pixels.
        """

        rows = await self._store.attachments(project_id=project_id)
        sections: list[str] = []
        remaining = max_chars
        skipped: list[str] = []
        for row in rows:
            if row.kind == "image":
                skipped.append(row.filename)
                continue
            text = await self.text_of(row)
            if not text.strip():
                skipped.append(row.filename)
                continue
            if remaining <= 0:
                skipped.append(row.filename)
                continue
            clipped = text[:remaining]
            remaining -= len(clipped)
            note = "" if len(clipped) == len(text) else "\n[Truncated.]"
            sections.append(f"Project file: {row.filename}\n{_fenced(clipped)}{note}")
        if skipped:
            sections.append(
                "Other project files (not included above): " + ", ".join(skipped)
            )
        return "\n\n".join(sections)

    async def purge_unreferenced(self) -> int:
        """Delete stored files no attachment row refers to any more."""

        started = time.monotonic()
        referenced = await self._store.referenced_attachment_hashes()

        def sweep() -> int:
            removed = 0
            if not self._root.exists():
                return 0
            for path in self._root.glob("*/*"):
                sha = path.name.split(".", 1)[0]
                if _stored_at.get(sha, -math.inf) >= started:
                    continue
                if sha not in referenced and path.is_file():
                    path.unlink(missing_ok=True)
                    removed += 1
            return removed

        return await asyncio.to_thread(sweep)


def _has_screen(message: ChatMessage) -> bool:
    """Whether a tool's result holds a picture it took."""

    return (
        message.role == "tool"
        and isinstance(message.content, list)
        and any(isinstance(part, ImagePart) for part in message.content)
    )


def _reference(part: ContentPart) -> str | None:
    if isinstance(part, ImagePart | DocumentPart):
        if part.path is not None and part.path.startswith(REFERENCE_PREFIX):
            return part.path
        return None
    if part.text.startswith(REFERENCE_PREFIX):
        return part.text.split("\n", 1)[0]
    return None


def _image_type(
    media_type: str,
) -> Literal["image/png", "image/jpeg", "image/webp", "image/gif"]:
    if media_type == "image/jpeg":
        return "image/jpeg"
    if media_type == "image/webp":
        return "image/webp"
    if media_type == "image/gif":
        return "image/gif"
    return "image/png"


def _pdf_name(row: AttachmentRow) -> str:
    name = (
        row.filename if row.filename.lower().endswith(".pdf") else f"{row.filename}.pdf"
    )
    return name[:255]


def attachment_wire(row: AttachmentRow) -> dict[str, object]:
    return {
        "id": row.id,
        "filename": row.filename,
        "media_type": row.media_type,
        "kind": row.kind,
        "byte_size": row.byte_size,
        "created_at": row.created_at,
        "pages": row.meta.get("pages"),
        "preview": row.meta.get("preview"),
        "session_id": row.session_id,
        "project_id": row.project_id,
    }


def references_in(content: object) -> list[str]:
    """Attachment ids a stored message refers to, in order."""

    if not isinstance(content, list):
        return []
    ids: list[str] = []
    for part in content:
        reference = _reference(part)
        if reference is not None:
            ids.append(reference.removeprefix(REFERENCE_PREFIX))
    return ids


def display_text(content: object) -> str | None:
    """A message's text as the reader wrote it, without attachment references."""

    if content is None:
        return None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    return "\n".join(
        part.text
        for part in content
        if isinstance(part, TextPart) and _reference(part) is None
    )
