"""Qdrant-only semantic memory.

SQLite remains the transactional conversation store. When semantic memory is
enabled, vectors are written only to Qdrant and embeddings are produced locally
with FastEmbed. Missing dependencies or an unavailable endpoint are represented
as an explicit degraded store rather than a silent fallback database.
"""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
import threading
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from ..audit import redact_sensitive
from ..logging_security import reported_failure

if TYPE_CHECKING:
    from fastembed import TextEmbedding
    from qdrant_client.models import Filter, PointStruct, ScoredPoint

    from .db import SessionStore


class _LegacySearchClient(Protocol):
    def search(
        self,
        *,
        collection_name: str,
        query_vector: list[float],
        limit: int,
        with_payload: bool,
        query_filter: Filter | None,
    ) -> list[ScoredPoint]: ...


#: Texts embedded and upserted per round trip when indexing a document. Large
#: enough that a 2,000-page PDF is ~75 calls rather than ~4,700; small enough
#: that one batch's vectors and payloads stay a few megabytes.
EMBED_BATCH_SIZE = 64

#: One text and the metadata stored beside its vector.
MemoryItem = tuple[str, dict[str, Any]]

_STORE_CACHE_LOCK = threading.Lock()
_STORE_CACHE_KEY: tuple[Any, ...] | None = None
_STORE_CACHE: VectorStore | None = None


@dataclass
class Recollection:
    text: str
    metadata: dict[str, Any]
    distance: float


class VectorStoreUnavailable(RuntimeError):
    pass


class VectorStore(Protocol):
    async def remember(self, text: str, metadata: dict[str, Any]) -> None: ...
    async def remember_many(self, items: Sequence[MemoryItem]) -> None: ...
    async def recall(
        self,
        query: str,
        limit: int = 3,
        *,
        session_id: str | None = None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Recollection]: ...
    async def delete_session(self, session_id: str) -> None: ...
    async def forget_document(self, document_id: str) -> None: ...
    async def health(self) -> dict[str, Any]: ...
    def close(self) -> None: ...
    @property
    def name(self) -> str: ...


class DisabledVectorStore:
    """Explicit opt-out; this is not a fallback vector database."""

    @property
    def name(self) -> str:
        return "disabled"

    async def remember(self, text: str, metadata: dict[str, Any]) -> None:
        return None

    async def remember_many(self, items: Sequence[MemoryItem]) -> None:
        return None

    async def recall(
        self,
        query: str,
        limit: int = 3,
        *,
        session_id: str | None = None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Recollection]:
        return []

    async def delete_session(self, session_id: str) -> None:
        return None

    async def forget_document(self, document_id: str) -> None:
        return None

    async def health(self) -> dict[str, Any]:
        return {"enabled": False, "adapter": "disabled", "healthy": True}

    def close(self) -> None:
        return None


class UnavailableQdrantVectorStore:
    def __init__(self, error: str) -> None:
        self.error = str(redact_sensitive(error))

    @property
    def name(self) -> str:
        return "qdrant-degraded"

    async def remember(self, text: str, metadata: dict[str, Any]) -> None:
        raise VectorStoreUnavailable(self.error)

    async def remember_many(self, items: Sequence[MemoryItem]) -> None:
        raise VectorStoreUnavailable(self.error)

    async def recall(
        self,
        query: str,
        limit: int = 3,
        *,
        session_id: str | None = None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Recollection]:
        raise VectorStoreUnavailable(self.error)

    async def delete_session(self, session_id: str) -> None:
        raise VectorStoreUnavailable(self.error)

    async def forget_document(self, document_id: str) -> None:
        raise VectorStoreUnavailable(self.error)

    async def health(self) -> dict[str, Any]:
        return {
            "enabled": True,
            "adapter": self.name,
            "healthy": False,
            "error": self.error,
        }

    def close(self) -> None:
        return None


class QdrantVectorStore:
    """Qdrant client/server storage with local FastEmbed inference."""

    def __init__(
        self,
        *,
        url: str,
        api_key: str | None,
        collection_prefix: str,
        embedding_model: str,
        timeout_seconds: float,
        local_path: Path | None = None,
    ) -> None:
        if os.name == "nt":
            # Hugging Face's cache has a supported copy-based fallback when
            # Windows Developer Mode/symlink privileges are unavailable. Its
            # default warning is promoted to an exception by our warning-clean
            # release tests, though, aborting an otherwise valid first model
            # download. Select the documented quiet fallback before importing
            # qdrant-client/FastEmbed (which snapshots this variable at import).
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        from qdrant_client import QdrantClient

        self._local = local_path is not None
        self._url = str(local_path) if local_path is not None else url
        self._model_name = embedding_model
        model_digest = hashlib.sha256(embedding_model.encode()).hexdigest()[:10]
        self._collection = f"{collection_prefix}_{model_digest}"
        if local_path is not None:
            # Embedded Qdrant: one process holds the directory, which is exactly
            # right for a desktop app with a single backend. No port is opened
            # and `timeout_seconds` is meaningless without a network hop.
            #
            # qdrant-client still probes SQLite's compile options with
            # ``with sqlite3.connect(':memory:')``. A sqlite connection context
            # commits/rolls back but does not close, so Python 3.14 reports a
            # ResourceWarning at shutdown. Python 3.11+ exposes the same answer
            # through sqlite3.threadsafety; seed Qdrant's cached decision and
            # avoid that leaking compatibility probe.
            import sqlite3

            from qdrant_client.local.persistence import CollectionPersistence

            if CollectionPersistence.CHECK_SAME_THREAD is None:
                CollectionPersistence.CHECK_SAME_THREAD = sqlite3.threadsafety != 3
            local_path.mkdir(parents=True, exist_ok=True)
            self._client = QdrantClient(path=str(local_path))
        else:
            self._client = QdrantClient(
                url=url,
                api_key=api_key,
                timeout=math.ceil(timeout_seconds),
                prefer_grpc=False,
            )
        # Loading FastEmbed can download/initialize a model. Keep it lazy so a
        # deletion-only cleanup never performs embedding work.
        self._embedder: TextEmbedding | None = None
        self._embedder_lock = threading.Lock()
        self._dimension: int | None = None
        self._ready = False
        self._collection_lock = threading.Lock()
        self._close_lock = threading.Lock()
        self._closed = False

    @property
    def name(self) -> str:
        return "qdrant-local" if self._local else "qdrant"

    def _embedder_instance(self) -> TextEmbedding:
        """The FastEmbed model, constructed once however many threads ask.

        Construction is what downloads the model on first use. Two callers
        racing past an unlocked ``is None`` check -- a chat turn's memory write
        and a document upload, say -- would each start the same download into
        the same cache directory.
        """

        lock = getattr(self, "_embedder_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._embedder_lock = lock
        with lock:
            if self._embedder is None:
                from fastembed import TextEmbedding

                self._embedder = TextEmbedding(
                    model_name=self._model_name, cache_dir=str(model_cache_dir())
                )
            return self._embedder

    def _embed_many(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = [
            [float(value) for value in vector]
            for vector in self._embedder_instance().embed(list(texts))
        ]
        if not vectors:
            raise VectorStoreUnavailable("FastEmbed returned no vector.")
        if len(vectors) != len(texts):
            raise VectorStoreUnavailable(
                f"FastEmbed returned {len(vectors)} vectors for {len(texts)} texts."
            )
        if any(not vector for vector in vectors):
            raise VectorStoreUnavailable("FastEmbed returned an empty vector.")
        return vectors

    def _embed(self, text: str) -> list[float]:
        return self._embed_many([text])[0]

    def _ensure_collection(self, dimension: int) -> None:
        from qdrant_client.models import Distance, VectorParams

        with self._collection_lock:
            if self._ready and self._dimension == dimension:
                return
            if not self._client.collection_exists(self._collection):
                try:
                    self._client.create_collection(
                        collection_name=self._collection,
                        vectors_config=VectorParams(
                            size=dimension, distance=Distance.COSINE
                        ),
                    )
                except Exception:
                    # Another first writer (thread/process) may have created it
                    # after our existence check. Only suppress that exact race.
                    if not self._client.collection_exists(self._collection):
                        raise
            info = self._client.get_collection(self._collection)
            configured = _collection_dimension(info)
            if configured is not None and configured != dimension:
                raise VectorStoreUnavailable(
                    f"Qdrant collection dimension {configured} "
                    "does not match embedding "
                    f"dimension {dimension}."
                )
            self._dimension = dimension
            self._ready = True

    @staticmethod
    def _point(text: str, metadata: dict[str, Any], vector: list[float]) -> PointStruct:
        """One Qdrant point, with an ID that is stable for its identity.

        A conversation turn is identified by its session and text, so a retried
        write is an upsert rather than a duplicate. Anything else that can share
        text with another record -- a library chunk, which two documents can hold
        verbatim -- must say who it is through ``memory_id``, or the second write
        takes over the first one's point.
        """

        from qdrant_client.models import PointStruct

        session_id = str(metadata.get("session_id") or "")
        digest = str(
            metadata.get("memory_id")
            or hashlib.sha256(f"{session_id}\0{text}".encode()).hexdigest()
        )
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"open-friday-memory:{digest}"))
        scalar_metadata = {
            key: value
            for key, value in metadata.items()
            if isinstance(value, (str, int, float, bool))
        }
        payload = {
            **scalar_metadata,
            "text": text,
            "content_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }
        return PointStruct(id=point_id, vector=vector, payload=payload)

    def _remember_sync(self, text: str, metadata: dict[str, Any]) -> None:
        self._remember_batch_sync([(text, metadata)])

    def _remember_batch_sync(self, items: Sequence[MemoryItem]) -> None:
        if not items:
            return
        vectors = self._embed_many([text for text, _metadata in items])
        self._ensure_collection(len(vectors[0]))
        self._client.upsert(
            collection_name=self._collection,
            points=[
                self._point(text, metadata, vector)
                for (text, metadata), vector in zip(items, vectors, strict=True)
            ],
            wait=True,
        )

    def _recall_sync(
        self,
        query: str,
        limit: int,
        session_id: str | None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Recollection]:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        vector = self._embed(query)
        self._ensure_collection(len(vector))
        # Conversation turns and library documents share one collection, so an
        # unfiltered recall mixes them: a document search would cite something
        # a user once said as if it were a source.
        conditions = [
            FieldCondition(key=key, match=MatchValue(value=value))
            for key, value in (("session_id", session_id), ("source_type", source_type))
            if value
        ]
        # Exclusion rather than inclusion is how conversation recall asks for
        # "not a document": turns written before 2.1.2 carry no source_type at
        # all, so requiring the tag would make every one of them unfindable.
        excluded = (
            [
                FieldCondition(
                    key="source_type", match=MatchValue(value=exclude_source_type)
                )
            ]
            if exclude_source_type
            else []
        )
        query_filter = (
            Filter(must=conditions or None, must_not=excluded or None)
            if conditions or excluded
            else None
        )
        # query_points is the current Qdrant client API; the compatibility
        # branch supports older supported qdrant-client versions.
        if hasattr(self._client, "query_points"):
            response = self._client.query_points(
                collection_name=self._collection,
                query=vector,
                limit=limit,
                with_payload=True,
                query_filter=query_filter,
            )
            hits = response.points
        else:
            legacy_client = cast(_LegacySearchClient, self._client)
            hits = legacy_client.search(
                collection_name=self._collection,
                query_vector=vector,
                limit=limit,
                with_payload=True,
                query_filter=query_filter,
            )
        result: list[Recollection] = []
        for hit in hits:
            payload = dict(hit.payload or {})
            text = str(payload.pop("text", ""))
            result.append(
                Recollection(
                    text=text,
                    metadata=payload,
                    distance=max(0.0, 1.0 - float(hit.score)),
                )
            )
        return result

    def _delete_session_sync(self, session_id: str) -> None:
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )

        prefix = self._collection.rsplit("_", 1)[0] + "_"
        collections = self._client.get_collections().collections
        for collection in collections:
            name = str(getattr(collection, "name", ""))
            if not name.startswith(prefix):
                continue
            self._client.delete(
                collection_name=name,
                points_selector=FilterSelector(
                    filter=Filter(
                        must=[
                            FieldCondition(
                                key="session_id",
                                match=MatchValue(value=session_id),
                            )
                        ]
                    )
                ),
                wait=True,
            )

    async def remember(self, text: str, metadata: dict[str, Any]) -> None:
        if text.strip():
            await asyncio.to_thread(self._remember_sync, text, metadata)

    async def remember_many(self, items: Sequence[MemoryItem]) -> None:
        """Embed and store many texts, one batch per round trip.

        Each batch is its own thread hop, so a long document yields to the event
        loop between batches and a cancelled upload stops at the next boundary
        instead of running to the end.
        """

        pending = [(text, metadata) for text, metadata in items if text.strip()]
        for start in range(0, len(pending), EMBED_BATCH_SIZE):
            await asyncio.to_thread(
                self._remember_batch_sync, pending[start : start + EMBED_BATCH_SIZE]
            )

    async def recall(
        self,
        query: str,
        limit: int = 3,
        *,
        session_id: str | None = None,
        source_type: str | None = None,
        exclude_source_type: str | None = None,
    ) -> list[Recollection]:
        if not query.strip():
            return []
        return await asyncio.to_thread(
            self._recall_sync,
            query,
            limit,
            session_id,
            source_type,
            exclude_source_type,
        )

    async def delete_session(self, session_id: str) -> None:
        await asyncio.to_thread(self._delete_session_sync, session_id)

    async def forget_document(self, document_id: str) -> None:
        """Drop every vector belonging to one library document.

        Re-indexing an edited document depends on this: without it the previous
        text stays retrievable and a question can be answered from a version of
        the document that no longer exists.
        """

        await asyncio.to_thread(self._forget_document_sync, document_id)

    def _forget_document_sync(self, document_id: str) -> None:
        from qdrant_client.models import (
            FieldCondition,
            Filter,
            FilterSelector,
            MatchValue,
        )

        if not self._client.collection_exists(self._collection):
            return
        self._client.delete(
            collection_name=self._collection,
            points_selector=FilterSelector(
                filter=Filter(
                    must=[
                        FieldCondition(
                            key="document_id", match=MatchValue(value=document_id)
                        )
                    ]
                )
            ),
            wait=True,
        )

    async def health(self) -> dict[str, Any]:
        try:
            collections = await asyncio.to_thread(self._client.get_collections)
            return {
                "enabled": True,
                "adapter": self.name,
                "healthy": True,
                "url": self._url,
                "collection": self._collection,
                "embedding_model": self._model_name,
                "collections": len(collections.collections),
            }
        except Exception as exc:
            return {
                "enabled": True,
                "adapter": self.name,
                "healthy": False,
                "url": self._url,
                "error": redact_sensitive(str(exc)),
            }

    def close(self) -> None:
        """Release local files and HTTP transports exactly once."""

        close_lock = getattr(self, "_close_lock", None)
        if close_lock is None:
            close_lock = threading.Lock()
            self._close_lock = close_lock
        with close_lock:
            if getattr(self, "_closed", False):
                return
            self._closed = True
            close = getattr(self._client, "close", None)
            if callable(close):
                close()


def local_vector_path() -> Path:
    r"""Where embedded Qdrant keeps its files.

    Under the configured data directory, never beside it: `%APPDATA%\code-chat`
    is a storage anchor and everything the app persists belongs inside it, so a
    backup or a reset covers the vectors too.
    """

    from ..config import config

    return Path(config.data_dir) / "vectors"


def model_cache_dir() -> Path:
    """Where FastEmbed keeps the embedding model it downloads on first use.

    FastEmbed's own default is the OS temp directory, which Windows Storage
    Sense and a Linux reboot both empty -- so the ~130 MB model downloaded again
    without a word, and offline the library simply stopped working. It lives
    beside the vectors instead. ``FASTEMBED_CACHE_PATH``, FastEmbed's own
    override, still wins for anyone who shares one cache between tools.
    """

    from ..config import config, load_config

    explicit = load_config().fastembed_cache_path
    if explicit:
        return Path(explicit)
    return Path(config.data_dir) / "models" / "fastembed"


def build_vector_store(*, enabled: bool | None = None) -> VectorStore:
    from ..services import get_settings_service

    global _STORE_CACHE_KEY, _STORE_CACHE
    try:
        service = get_settings_service()
        settings = service.get_settings().memory
        use_memory = settings.enabled if enabled is None else enabled
        if not use_memory:
            if enabled is None:
                reset_vector_store_cache()
            return DisabledVectorStore()
        local = settings.backend == "local"
        api_key = None if local else service.resolve_memory_secret()
        path = local_vector_path() if local else None
        # `backend` and the resolved path are part of the key: without them,
        # switching from a server to the embedded store kept handing back the
        # server client, and the setting appeared to do nothing until restart.
        cache_key = (
            settings.backend,
            str(path) if path is not None else settings.url,
            settings.collection_prefix,
            settings.embedding_model,
            settings.timeout_seconds,
            hashlib.sha256((api_key or "").encode("utf-8")).hexdigest(),
        )
        with _STORE_CACHE_LOCK:
            if cache_key == _STORE_CACHE_KEY and _STORE_CACHE is not None:
                return _STORE_CACHE
            previous = _STORE_CACHE
            _STORE_CACHE_KEY = None
            _STORE_CACHE = None
            # Embedded Qdrant exclusively owns its directory. Close the old
            # client before opening a replacement for the same local path.
            _close_vector_store(previous)
            store = QdrantVectorStore(
                url=settings.url,
                api_key=api_key,
                collection_prefix=settings.collection_prefix,
                embedding_model=settings.embedding_model,
                timeout_seconds=settings.timeout_seconds,
                local_path=path,
            )
            _STORE_CACHE_KEY = cache_key
            _STORE_CACHE = store
        return store
    except Exception as exc:
        if enabled is False:
            return DisabledVectorStore()
        return UnavailableQdrantVectorStore(
            f"Qdrant vector memory is unavailable: {str(exc)[:1_500]}"
        )


def active_vector_name(*, enabled: bool | None = None) -> str:
    if enabled is not None:
        return "qdrant" if enabled else "disabled"
    try:
        from ..services import get_settings_service

        return (
            "qdrant"
            if get_settings_service().get_settings().memory.enabled
            else "disabled"
        )
    except Exception:
        return "qdrant-degraded"


def reset_vector_store_cache() -> None:
    global _STORE_CACHE_KEY, _STORE_CACHE
    with _STORE_CACHE_LOCK:
        previous = _STORE_CACHE
        _STORE_CACHE_KEY = None
        _STORE_CACHE = None
    _close_vector_store(previous)


def _close_vector_store(store: VectorStore | None) -> None:
    if store is None:
        return
    # Cache invalidation/shutdown must still permit replacing a broken transport.
    with reported_failure("_close_vector_store"):
        store.close()


async def flush_vector_deletions(
    sessions: SessionStore,
    *,
    limit: int = 100,
) -> dict[str, Any]:
    """Retry durable Qdrant cleanup tombstones without blocking session deletion."""

    pending = await sessions.vector_deletions(limit)
    if not pending:
        return {"completed": 0, "pending": 0, "error": None}
    vectors = await asyncio.to_thread(build_vector_store, enabled=True)
    completed = 0
    last_error: str | None = None
    for session_id in pending:
        try:
            await vectors.delete_session(session_id)
        except Exception as exc:
            last_error = str(redact_sensitive(str(exc))) or type(exc).__name__
            await sessions.fail_vector_deletion(session_id, last_error)
            continue
        await sessions.complete_vector_deletion(session_id)
        completed += 1
    remaining = len(await sessions.vector_deletions(limit=1_000))
    return {"completed": completed, "pending": remaining, "error": last_error}


def _collection_dimension(info: Any) -> int | None:
    try:
        vectors = info.config.params.vectors
        if hasattr(vectors, "size"):
            return int(vectors.size)
    except (AttributeError, TypeError, ValueError):
        return None
    return None


__all__ = [
    "DisabledVectorStore",
    "QdrantVectorStore",
    "Recollection",
    "UnavailableQdrantVectorStore",
    "VectorStore",
    "VectorStoreUnavailable",
    "active_vector_name",
    "build_vector_store",
    "flush_vector_deletions",
    "local_vector_path",
    "reset_vector_store_cache",
]
