"""The library service: ingest, index, retrieve, delete.

Uses a fake vector store. FastEmbed downloads a ~130 MB ONNX model on first use
and that is a deliberate, user-triggered event, not something a test suite
should do.
"""

from __future__ import annotations

import pytest

from app.memory.db import SessionStore
from app.memory.vector import Recollection, VectorStoreUnavailable
from app.rag.ingest import IngestError
from app.rag.service import LibraryService


class _FakeVectors:
    name = "fake"

    def __init__(self, *, fail_on_remember: bool = False) -> None:
        self.stored: list[tuple[str, dict]] = []
        self.deleted: list[str] = []
        self.fail_on_remember = fail_on_remember

    async def remember(self, text: str, metadata: dict) -> None:
        if self.fail_on_remember:
            raise VectorStoreUnavailable("Qdrant is not running")
        self.stored.append((text, metadata))

    async def remember_many(self, items) -> None:
        for text, metadata in items:
            await self.remember(text, metadata)

    async def recall(self, query, limit=3, *, session_id=None, source_type=None):
        return [
            Recollection(text=text, metadata=metadata, distance=0.1)
            for text, metadata in self.stored
            if query.lower() in text.lower()
            and (source_type is None or metadata.get("source_type") == source_type)
        ][:limit]

    async def delete_session(self, session_id: str) -> None:
        self.deleted.append(session_id)

    async def forget_document(self, document_id: str) -> None:
        self.stored = [
            item for item in self.stored if item[1].get("document_id") != document_id
        ]
        self.deleted.append(document_id)

    async def health(self) -> dict:
        return {"enabled": True, "adapter": "fake", "healthy": True}


@pytest.fixture
def service(tmp_path):
    store = SessionStore(tmp_path / "code_chat.db")
    vectors = _FakeVectors()
    return LibraryService(store, vectors), store, vectors


@pytest.mark.asyncio
async def test_adding_a_document_indexes_its_chunks(service):
    library, _store, vectors = service

    document = await library.add(b"The answer is 42. " * 200, filename="answers.txt")

    assert document.status == "ready"
    assert document.chunk_count > 0
    assert len(vectors.stored) == document.chunk_count
    # Every vector carries what a citation needs to name its origin.
    for _text, metadata in vectors.stored:
        assert metadata["document_id"] == document.id
        assert metadata["source_type"] == "document"
        assert metadata["title"] == "answers.txt"


@pytest.mark.asyncio
async def test_a_document_that_cannot_be_read_is_recorded_as_failed(service):
    library, store, _vectors = service

    with pytest.raises(IngestError):
        await library.add(b"   ", filename="empty.txt")

    # And nothing half-created is left behind claiming to be ready.
    assert await store.documents() == []


@pytest.mark.asyncio
async def test_an_indexing_failure_is_visible_rather_than_silent(tmp_path):
    # If the embedder cannot run -- no model downloaded yet, no Qdrant server --
    # the document must say so. Silently storing zero vectors would leave a
    # document that looks indexed and answers nothing.
    store = SessionStore(tmp_path / "code_chat.db")
    library = LibraryService(store, _FakeVectors(fail_on_remember=True))

    with pytest.raises(VectorStoreUnavailable):
        await library.add(b"some readable text", filename="notes.txt")

    (document,) = await store.documents()
    assert document.status == "failed"
    assert "Qdrant" in (document.error or "")


@pytest.mark.asyncio
async def test_search_returns_chunks_with_their_document(service):
    library, _store, _vectors = service
    document = await library.add(
        b"Wombats are nocturnal marsupials.", filename="wombats.md"
    )

    hits = await library.search("wombats")

    assert len(hits) == 1
    assert hits[0].document_id == document.id
    assert hits[0].title == "wombats.md"
    assert "Wombats" in hits[0].text


@pytest.mark.asyncio
async def test_search_never_returns_conversation_memories(service):
    library, _store, vectors = service
    await library.add(b"Wombats are nocturnal.", filename="wombats.md")
    # A conversation turn that would match the query on text alone.
    vectors.stored.append(
        ("Q: wombats?\nA: I do not know.", {"source_type": "conversation_turn"})
    )

    hits = await library.search("wombats")

    assert [hit.title for hit in hits] == ["wombats.md"]


@pytest.mark.asyncio
async def test_reindexing_replaces_the_previous_vectors(service):
    library, store, vectors = service
    document = await library.add(b"original text about otters", filename="o.md")
    first_count = len(vectors.stored)

    await library.reindex(document.id, b"completely different text about badgers")

    assert vectors.deleted.count(document.id) == 1
    assert len(vectors.stored) > 0
    assert all("otters" not in text for text, _ in vectors.stored)
    assert first_count >= 1
    chunks = await store.document_chunks(document.id)
    assert all("otters" not in chunk.text for chunk in chunks)


@pytest.mark.asyncio
async def test_deleting_a_document_removes_its_vectors_too(service):
    library, store, vectors = service
    document = await library.add(b"text to forget", filename="f.md")

    assert await library.delete(document.id) is True

    assert await store.document(document.id) is None
    assert vectors.stored == []
    assert document.id in vectors.deleted


@pytest.mark.asyncio
async def test_deleting_an_unknown_document_is_not_an_error(service):
    library, _store, _vectors = service

    assert await library.delete("nope") is False
