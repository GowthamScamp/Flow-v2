"""The adapter names `/memory/test` can report, pinned to the frontend union.

``MemoryHealth.adapter`` in ``frontend/src/api/types.ts`` is hand-written, not
generated -- there is no OpenAPI response model behind ``/memory/test`` to
derive it from. It said ``"disabled" | "qdrant"`` while the embedded store had
already started reporting ``qdrant-local``, so the declared type excluded a
value the backend really sends. Nothing failed, because nothing narrows on it
yet; the first code that does would have been wrong.

This test is the binding: adding a store, or renaming one, fails here and names
the file that has to change with it.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from app.memory.vector import (
    DisabledVectorStore,
    QdrantVectorStore,
    UnavailableQdrantVectorStore,
)

#: Must equal the `adapter` union in frontend/src/api/types.ts.
EXPECTED_ADAPTER_NAMES = {"disabled", "qdrant", "qdrant-local", "qdrant-degraded"}


def _health(store) -> dict:
    return asyncio.run(store.health())


def test_the_disabled_store_reports_disabled():
    assert _health(DisabledVectorStore())["adapter"] == "disabled"


def test_an_unavailable_store_reports_the_same_name_in_health():
    # This store used to hardcode "qdrant" in `health()` while its `name` said
    # "qdrant-degraded" -- the one store whose two answers disagreed. It was
    # pinned as a known inconsistency and corrected in 2.1.3. The UI branches
    # on `healthy` and shows `error`, so no reader depended on the old value.
    store = UnavailableQdrantVectorStore("Qdrant is unreachable")

    assert store.name == "qdrant-degraded"
    assert _health(store)["adapter"] == store.name
    assert _health(store)["healthy"] is False


def test_the_embedded_store_is_distinguishable_from_a_server(tmp_path: Path):
    # The whole point of the name: "connected to Qdrant" and "opened a directory
    # under the app's data folder" are different claims, and the UI shows one.
    local = QdrantVectorStore(
        url="http://127.0.0.1:6333",
        api_key=None,
        collection_prefix="friday",
        embedding_model="BAAI/bge-small-en-v1.5",
        timeout_seconds=30,
        local_path=tmp_path / "vectors",
    )
    try:
        assert local.name == "qdrant-local"
        assert _health(local)["adapter"] == "qdrant-local"
        # The reported location is the directory, not the unused URL.
        assert str(tmp_path) in _health(local)["url"]
    finally:
        close = getattr(local, "_client", None)
        if close is not None:
            close.close()


def test_every_reported_name_is_one_the_frontend_declares(tmp_path: Path):
    local = QdrantVectorStore(
        url="http://127.0.0.1:6333",
        api_key=None,
        collection_prefix="friday",
        embedding_model="BAAI/bge-small-en-v1.5",
        timeout_seconds=30,
        local_path=tmp_path / "vectors",
    )
    try:
        reported = {
            DisabledVectorStore().name,
            UnavailableQdrantVectorStore("x").name,
            local.name,
            # The server variant's name, without opening a connection.
            "qdrant",
        }
        assert reported == EXPECTED_ADAPTER_NAMES, (
            "a vector store's name changed; update the MemoryHealth.adapter "
            "union in frontend/src/api/types.ts to match"
        )
    finally:
        close = getattr(local, "_client", None)
        if close is not None:
            close.close()
