"""The document library against a real in-process Qdrant, not a list.

`test_rag_service.py` uses a fake store that appends to a Python list, so it
could never show what Qdrant does with point IDs, partial writes, or filters.
Each test here was written against a defect the fake hid:

* point IDs were derived from chunk text alone, so the same file added twice --
  or two documents sharing a paragraph -- wrote to one point, and deleting one
  document deleted the other's passages;
* a failed index left its first chunks searchable;
* search returned passages from documents that were not ``ready``;
* every chunk was embedded and upserted on its own round trip;
* conversation recall required a tag that turns written before 2.1.2 lack.

The embedder is a deterministic bag-of-words stub, so nothing is downloaded.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import threading

import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import FieldCondition, Filter, MatchValue

from app.memory.db import SessionStore
from app.memory.vector import QdrantVectorStore, VectorStoreUnavailable
from app.rag.service import LibraryService

_DIMENSIONS = 16


class _HashEmbedder:
    def __init__(self, *, fail_from_call: int | None = None) -> None:
        self.batch_sizes: list[int] = []
        self.fail_from_call = fail_from_call

    def embed(self, texts):
        texts = list(texts)
        self.batch_sizes.append(len(texts))
        if (
            self.fail_from_call is not None
            and len(self.batch_sizes) >= self.fail_from_call
        ):
            raise VectorStoreUnavailable("the embedding model stopped responding")
        for text in texts:
            vector = [0.0] * _DIMENSIONS
            for word in text.lower().split():
                digest = hashlib.sha256(word.strip(".,").encode()).hexdigest()
                vector[int(digest, 16) % _DIMENSIONS] += 1.0
            # Cosine distance is undefined for a zero vector.
            vector[0] += 0.01
            yield vector


def _qdrant(embedder: _HashEmbedder) -> QdrantVectorStore:
    store = QdrantVectorStore.__new__(QdrantVectorStore)
    store._local = True
    store._url = ":memory:"
    store._model_name = "stub"
    store._collection = "open_friday_library_test"
    store._client = QdrantClient(location=":memory:")
    store._embedder = embedder
    store._embedder_lock = threading.Lock()
    store._dimension = None
    store._ready = False
    store._collection_lock = threading.Lock()
    store._close_lock = threading.Lock()
    store._closed = False
    return store


@pytest.fixture
def library(tmp_path):
    embedder = _HashEmbedder()
    vectors = _qdrant(embedder)
    store = SessionStore(tmp_path / "code_chat.db")
    yield LibraryService(store, vectors), store, vectors, embedder
    vectors.close()


def _points_for(vectors: QdrantVectorStore, document_id: str) -> int:
    if not vectors._client.collection_exists(vectors._collection):
        return 0
    return vectors._client.count(
        vectors._collection,
        count_filter=Filter(
            must=[
                FieldCondition(key="document_id", match=MatchValue(value=document_id))
            ]
        ),
        exact=True,
    ).count


def _paragraphs(count: int, topic: str) -> bytes:
    return "\n\n".join(
        f"Paragraph {index} explains how {topic} behave at night, in some detail. " * 6
        for index in range(count)
    ).encode()


@pytest.mark.asyncio
async def test_the_same_file_added_twice_keeps_two_independent_copies(library):
    service, _store, vectors, _embedder = library
    body = _paragraphs(6, "wombats")

    first = await service.add(body, filename="wombats.md")
    second = await service.add(body, filename="wombats-copy.md")

    assert _points_for(vectors, first.id) == first.chunk_count
    assert _points_for(vectors, second.id) == second.chunk_count

    # Removing one copy must not take the other copy's passages with it.
    await service.delete(first.id)

    hits = await service.search("wombats night", limit=10)
    assert hits, "the surviving copy lost its vectors"
    assert {hit.document_id for hit in hits} == {second.id}


@pytest.mark.asyncio
async def test_a_failed_index_leaves_nothing_searchable(tmp_path):
    embedder = _HashEmbedder(fail_from_call=2)
    vectors = _qdrant(embedder)
    store = SessionStore(tmp_path / "code_chat.db")
    service = LibraryService(store, vectors)
    try:
        with pytest.raises(VectorStoreUnavailable):
            await service.add(_paragraphs(400, "badgers"), filename="badgers.md")

        (document,) = await store.documents()
        assert document.status == "failed"
        # The first batch was written before the failure; it must not survive
        # to answer questions from a document the library calls failed.
        assert _points_for(vectors, document.id) == 0
        embedder.fail_from_call = None
        assert await service.search("badgers night") == []
    finally:
        vectors.close()


@pytest.mark.asyncio
async def test_search_skips_a_document_that_is_not_ready(library):
    service, store, _vectors, _embedder = library
    document = await service.add(_paragraphs(2, "otters"), filename="otters.md")
    assert await service.search("otters night")

    await store.set_document_status(document.id, "failed", error="simulated")

    assert await service.search("otters night") == []


@pytest.mark.asyncio
async def test_indexing_embeds_in_batches_not_one_chunk_at_a_time(library):
    service, _store, vectors, embedder = library

    document = await service.add(_paragraphs(400, "echidnas"), filename="echidnas.md")

    assert document.chunk_count > 64
    assert max(embedder.batch_sizes) <= 64
    assert len(embedder.batch_sizes) == math.ceil(document.chunk_count / 64)
    assert _points_for(vectors, document.id) == document.chunk_count


@pytest.mark.asyncio
async def test_concurrent_reindexes_of_one_document_leave_one_consistent_version(
    library,
):
    service, store, vectors, _embedder = library
    document = await service.add(_paragraphs(3, "quolls"), filename="quolls.md")

    await asyncio.gather(
        service.reindex(document.id, _paragraphs(30, "numbats")),
        service.reindex(document.id, b"A single short line about bilbies."),
    )

    chunks = await store.document_chunks(document.id)
    assert _points_for(vectors, document.id) == len(chunks)


@pytest.mark.asyncio
async def test_conversation_recall_still_finds_turns_written_before_tagging():
    vectors = _qdrant(_HashEmbedder())
    try:
        # A turn from 2.1.1 or earlier carries no source_type at all.
        await vectors.remember("python asyncio question", {"session_id": "s1"})
        await vectors.remember(
            "python asyncio chapter",
            {
                "document_id": "d1",
                "source_type": "document",
                "memory_id": "document:d1:0",
            },
        )

        recalled = await vectors.recall(
            "python asyncio", limit=5, session_id=None, exclude_source_type="document"
        )

        assert [item.text for item in recalled] == ["python asyncio question"]
    finally:
        vectors.close()
