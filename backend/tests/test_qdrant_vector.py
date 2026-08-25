from __future__ import annotations

import hashlib
import threading

import pytest
from qdrant_client import QdrantClient

from app.memory.vector import (
    QdrantVectorStore,
    UnavailableQdrantVectorStore,
    VectorStoreUnavailable,
    flush_vector_deletions,
)
from app.memory.db import SessionStore


class _FakeEmbedder:
    def embed(self, texts):
        for text in texts:
            lowered = text.lower()
            yield [
                1.0 if "python" in lowered else 0.1,
                1.0 if "database" in lowered else 0.1,
                1.0,
            ]


def _memory_store(model: str = "BAAI/bge-small-en-v1.5") -> QdrantVectorStore:
    store = QdrantVectorStore.__new__(QdrantVectorStore)
    store._url = ":memory:"
    store._model_name = model
    store._collection = (
        f"open_friday_test_{hashlib.sha256(model.encode()).hexdigest()[:10]}"
    )
    store._client = QdrantClient(location=":memory:")
    store._embedder = _FakeEmbedder()
    store._dimension = None
    store._ready = False
    store._collection_lock = threading.Lock()
    return store


@pytest.mark.asyncio
async def test_qdrant_memory_is_deterministic_session_filtered_and_deletable():
    store = _memory_store()
    first_metadata = {
        "session_id": "session-a",
        "run_id": "run-1",
        "source_type": "conversation_turn",
    }
    await store.remember("Python async details", first_metadata)
    # The stable session/content identity makes a retry an upsert, not a duplicate.
    await store.remember("Python async details", first_metadata)
    await store.remember(
        "Python database detail from another session",
        {"session_id": "session-b", "run_id": "run-2"},
    )

    count = store._client.count(store._collection, exact=True).count
    assert count == 2

    recalled = await store.recall("Python", limit=10, session_id="session-a")
    assert [item.text for item in recalled] == ["Python async details"]
    assert recalled[0].metadata["session_id"] == "session-a"
    assert recalled[0].metadata["source_type"] == "conversation_turn"
    assert len(recalled[0].metadata["content_hash"]) == 64

    await store.delete_session("session-a")
    assert await store.recall("Python", limit=10, session_id="session-a") == []
    remaining = await store.recall("Python", limit=10, session_id="session-b")
    assert [item.metadata["session_id"] for item in remaining] == ["session-b"]


@pytest.mark.asyncio
async def test_qdrant_collection_is_namespaced_by_embedding_model_identity():
    first = _memory_store("model/one")
    second = _memory_store("model/two")
    assert first._collection != second._collection


@pytest.mark.asyncio
async def test_unavailable_qdrant_is_explicitly_degraded():
    store = UnavailableQdrantVectorStore("endpoint offline")
    health = await store.health()
    assert health == {
        "enabled": True,
        "adapter": "qdrant",
        "healthy": False,
        "error": "endpoint offline",
    }
    with pytest.raises(VectorStoreUnavailable, match="endpoint offline"):
        await store.recall("query", session_id="session-a")


@pytest.mark.asyncio
async def test_session_deletion_retries_qdrant_cleanup_from_durable_outbox(
    tmp_path, monkeypatch
):
    sessions = SessionStore(tmp_path / "sessions.db")
    session_id = await sessions.create_session("coding")
    await sessions.delete(session_id)

    class Deletions:
        def __init__(self):
            self.fail = True
            self.calls: list[str] = []

        async def delete_session(self, value: str) -> None:
            self.calls.append(value)
            if self.fail:
                raise VectorStoreUnavailable("offline")

    vectors = Deletions()
    monkeypatch.setattr("app.memory.vector.build_vector_store", lambda **_kwargs: vectors)

    degraded = await flush_vector_deletions(sessions)
    assert degraded["pending"] == 1
    assert degraded["error"] == "offline"

    vectors.fail = False
    healthy = await flush_vector_deletions(sessions)
    assert healthy["completed"] == 1
    assert healthy["pending"] == 0
    assert vectors.calls == [session_id, session_id]
