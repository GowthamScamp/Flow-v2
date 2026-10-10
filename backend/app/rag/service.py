"""The document library: ingest a file, index it, retrieve from it.

Chat mode had no retrieval at all. An attachment was pasted into the prompt and
truncated at twelve thousand characters, so a long document could not be asked
about and nothing survived the turn. This stores a document once, in chunks, so
a question pulls only the passages that answer it — and so it is still there
tomorrow.

Indexing is deliberately *not* fire-and-forget. If the embedder cannot run —
FastEmbed's model has not been downloaded yet, or a configured Qdrant server is
down — the document is marked failed with the reason, and the caller sees the
error. A library entry that looks indexed and answers nothing is the worst
outcome available. The mirror image matters as much: a document marked failed
must not keep answering from whatever part of it was written before the error.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass

from ..audit import redact_sensitive
from ..memory.db import DocumentRow, SessionStore
from ..memory.vector import VectorStore
from .chunker import chunk_text
from .ingest import IngestError, extract_text, guess_media_type

#: How many chunks a single search returns. Enough context to answer from,
#: small enough that the model still reads all of it.
DEFAULT_SEARCH_LIMIT = 5

#: Per-document locks. A `LibraryService` is built per request, so the locks
#: cannot live on the instance. Reference-counted so a finished document leaves
#: nothing behind; the event loop is single-threaded, so the counts need no lock.
_DOCUMENT_LOCKS: dict[str, asyncio.Lock] = {}
_DOCUMENT_LOCK_USERS: dict[str, int] = {}


@asynccontextmanager
async def _document_lock(document_id: str) -> AsyncIterator[None]:
    """Serialize every change to one document's chunks and vectors.

    Two reindexes of the same document interleaved their deletes and writes:
    both dropped the old vectors, then both wrote, and the library ended up
    holding vectors from both versions while SQLite held one -- with a
    `chunk_count` that matched neither.
    """

    lock = _DOCUMENT_LOCKS.setdefault(document_id, asyncio.Lock())
    _DOCUMENT_LOCK_USERS[document_id] = _DOCUMENT_LOCK_USERS.get(document_id, 0) + 1
    try:
        async with lock:
            yield
    finally:
        remaining = _DOCUMENT_LOCK_USERS[document_id] - 1
        if remaining:
            _DOCUMENT_LOCK_USERS[document_id] = remaining
        else:
            del _DOCUMENT_LOCK_USERS[document_id]
            _DOCUMENT_LOCKS.pop(document_id, None)


@dataclass
class LibraryHit:
    """One retrieved passage, with what a citation needs to name its origin."""

    document_id: str
    title: str
    text: str
    distance: float


class LibraryService:
    def __init__(self, store: SessionStore, vectors: VectorStore) -> None:
        self._store = store
        self._vectors = vectors

    async def documents(self) -> list[DocumentRow]:
        return await self._store.documents()

    async def add(
        self, data: bytes, *, filename: str, media_type: str | None = None
    ) -> DocumentRow:
        """Read, chunk and index a file. Raises if it cannot be made useful."""

        resolved_type = media_type or guess_media_type(filename)
        # Extraction first, before a row exists: a file that cannot be read is
        # not a failed document, it is not a document at all, and leaving a
        # permanently broken entry in the library would be noise the user then
        # has to clean up.
        text = await extract_text(data, filename=filename, media_type=resolved_type)

        document = await self._store.add_document(
            title=filename,
            source="upload",
            media_type=resolved_type,
            byte_size=len(data),
        )
        async with _document_lock(document.id):
            await self._index(document.id, filename, text)
        indexed = await self._store.document(document.id)
        assert indexed is not None
        return indexed

    async def add_text(
        self, text: str, *, title: str, source: str, media_type: str
    ) -> DocumentRow:
        """Index text that was read elsewhere (a web page the user added)."""

        cleaned = text.strip()
        if not cleaned:
            raise IngestError("no readable text was found at that address.")
        document = await self._store.add_document(
            title=title[:200] or source[:200],
            source=source[:2_000],
            media_type=media_type,
            byte_size=len(cleaned.encode("utf-8")),
        )
        async with _document_lock(document.id):
            await self._index(document.id, document.title, cleaned)
        indexed = await self._store.document(document.id)
        assert indexed is not None
        return indexed

    async def reindex(self, document_id: str, data: bytes) -> DocumentRow:
        document = await self._store.document(document_id)
        if document is None:
            raise KeyError(document_id)
        text = await extract_text(
            data, filename=document.title, media_type=document.media_type
        )
        async with _document_lock(document_id):
            # Drop the old vectors before writing new ones. Otherwise the
            # previous text stays retrievable and a question can be answered
            # from a version of the document that no longer exists.
            await self._vectors.forget_document(document_id)
            await self._index(document_id, document.title, text)
        updated = await self._store.document(document_id)
        if updated is None:
            # Deleted while this reindex waited for the lock.
            raise KeyError(document_id)
        return updated

    async def _index(self, document_id: str, title: str, text: str) -> None:
        await self._store.set_document_status(document_id, "indexing")
        chunks = chunk_text(text)
        try:
            await self._store.replace_document_chunks(document_id, chunks)
            await self._vectors.remember_many(
                [
                    (
                        chunk,
                        {
                            "document_id": document_id,
                            "title": title,
                            "ordinal": ordinal,
                            "source_type": "document",
                            # The point's identity. Without it the ID came from
                            # the text alone, so two documents holding the same
                            # paragraph -- or the same file added twice -- wrote
                            # to one point, and deleting either one deleted the
                            # other's passage.
                            "memory_id": f"document:{document_id}:{ordinal}",
                        },
                    )
                    for ordinal, chunk in enumerate(chunks)
                ]
            )
        except (Exception, asyncio.CancelledError) as exc:
            # Whatever was written before the failure must not stay
            # searchable; a failed document answering from its first pages is
            # a partial truth presented as the whole.
            with suppress(Exception):
                await self._vectors.forget_document(document_id)
            await self._store.set_document_status(
                document_id,
                "failed",
                error=str(redact_sensitive(str(exc))) or type(exc).__name__,
            )
            raise
        await self._store.set_document_status(document_id, "ready")

    async def search(
        self, query: str, *, limit: int = DEFAULT_SEARCH_LIMIT
    ) -> list[LibraryHit]:
        if not query.strip():
            return []
        recalled = await self._vectors.recall(
            query, limit=max(1, int(limit)), source_type="document"
        )
        candidates = [
            item for item in recalled if str(item.metadata.get("document_id") or "")
        ]
        if not candidates:
            return []
        # Only a document the library calls ready may answer. A failed or
        # half-indexed document, or one deleted since its vectors were written,
        # would otherwise be cited as a source nobody can open.
        statuses = await self._store.document_statuses(
            [str(item.metadata["document_id"]) for item in candidates]
        )
        hits: list[LibraryHit] = []
        for item in candidates:
            document_id = str(item.metadata["document_id"])
            if statuses.get(document_id) != "ready":
                continue
            hits.append(
                LibraryHit(
                    document_id=document_id,
                    title=str(item.metadata.get("title") or "Untitled"),
                    text=item.text,
                    distance=item.distance,
                )
            )
        return hits

    async def delete(self, document_id: str) -> bool:
        async with _document_lock(document_id):
            if await self._store.document(document_id) is None:
                return False
            # Vectors first: a row deleted while its vectors survive leaves
            # passages that retrieve and cite a document nothing can open.
            await self._vectors.forget_document(document_id)
            return await self._store.delete_document(document_id)


__all__ = ["DEFAULT_SEARCH_LIMIT", "LibraryHit", "LibraryService"]
