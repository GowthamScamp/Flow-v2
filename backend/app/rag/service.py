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
outcome available.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..memory.db import DocumentRow, SessionStore
from ..memory.vector import VectorStore
from .chunker import chunk_text
from .ingest import extract_text, guess_media_type

#: How many chunks a single search returns. Enough context to answer from,
#: small enough that the model still reads all of it.
DEFAULT_SEARCH_LIMIT = 5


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
        await self._index(document.id, filename, text)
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
        # Drop the old vectors before writing new ones. Otherwise the previous
        # text stays retrievable and a question can be answered from a version
        # of the document that no longer exists.
        await self._vectors.forget_document(document_id)
        await self._index(document_id, document.title, text)
        updated = await self._store.document(document_id)
        assert updated is not None
        return updated

    async def _index(self, document_id: str, title: str, text: str) -> None:
        await self._store.set_document_status(document_id, "indexing")
        chunks = chunk_text(text)
        try:
            await self._store.replace_document_chunks(document_id, chunks)
            for ordinal, chunk in enumerate(chunks):
                await self._vectors.remember(
                    chunk,
                    {
                        "document_id": document_id,
                        "title": title,
                        "ordinal": ordinal,
                        "source_type": "document",
                    },
                )
        except Exception as exc:
            await self._store.set_document_status(
                document_id, "failed", error=str(exc)[:2_000] or type(exc).__name__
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
        hits: list[LibraryHit] = []
        for item in recalled:
            document_id = str(item.metadata.get("document_id") or "")
            if not document_id:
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
        if await self._store.document(document_id) is None:
            return False
        # Vectors first: a row deleted while its vectors survive leaves passages
        # that retrieve and cite a document nothing can open.
        await self._vectors.forget_document(document_id)
        return await self._store.delete_document(document_id)


__all__ = ["DEFAULT_SEARCH_LIMIT", "LibraryHit", "LibraryService"]
