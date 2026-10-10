"""Bridge per-run research working memory to durable provenance records."""

from __future__ import annotations

import hashlib
import time

from ..research.quality import classify, normalize_url
from ..tools.research.notes import Note, NotesStore, Source, SourceMeta
from .db import ResearchNoteRow, ResearchSourceRow, SessionStore


def _stable_id(*parts: str) -> str:
    digest = hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()
    return digest[:32]


class ResearchPersistence:
    def __init__(self, store: SessionStore, session_id: str) -> None:
        self._store = store
        self._session_id = session_id
        self._run_id: str | None = None
        self._question = ""
        self._enabled = True
        self._source_ids: dict[int, str] = {}
        self._note_ids: dict[int, str] = {}

    def begin_run(
        self, run_id: str, question: str, *, retain_history: bool = True
    ) -> None:
        self._run_id = run_id
        self._question = question.strip()[:2_000]
        self._enabled = retain_history

    async def persist_source(
        self, source: Source, content_type: str
    ) -> ResearchSourceRow | None:
        if not self._enabled:
            return None
        source_id = _stable_id("source", self._session_id, source.url)
        meta = source.meta
        row = await self._store.upsert_research_source(
            source_id,
            self._session_id,
            run_id=self._run_id,
            url=source.url,
            title=source.title or "",
            status="fetched",
            metadata={
                "media_type": content_type[:200],
                "kind": meta.kind,
                "authority": classify(source.url),
            },
            content_hash=source.content_hash,
            retrieved_at=time.time(),
            error=None,
            publisher=meta.publisher,
            author=meta.author,
            published_at=meta.published_at,
            normalized_url=normalize_url(source.url),
        )
        document_id = _stable_id("document", row.id, source.content_hash)
        await self._store.upsert_research_document(
            document_id,
            row.id,
            media_type=content_type[:200] or "text/plain",
            content=source.content,
            content_hash=source.content_hash,
        )
        self._source_ids[source.id] = row.id
        return row

    async def persist_note(self, note: Note) -> ResearchNoteRow | None:
        if not self._enabled:
            return None
        persistent_source_id = self._source_ids.get(note.source_id or -1)
        if persistent_source_id is None:
            raise ValueError("note source was not durably registered")
        excerpt = (note.excerpt or "").strip()
        if not excerpt:
            raise ValueError("persistent notes require a supporting excerpt")
        note_id = _stable_id(
            "note",
            self._session_id,
            persistent_source_id,
            self._question,
            note.text,
            excerpt,
        )
        row = await self._store.upsert_research_note(
            note_id,
            self._session_id,
            run_id=self._run_id,
            source_id=persistent_source_id,
            question=(note.question or self._question)[:2_000],
            excerpt=excerpt,
            note=note.text,
            claim=note.text,
            locator=note.locator,
        )
        self._note_ids[note.id] = row.id
        return row

    def source_id(self, local_source_id: int) -> str | None:
        """Resolve a run-local source number to its durable provenance ID."""

        return self._source_ids.get(local_source_id)

    def note_id(self, local_note_id: int) -> str | None:
        """Resolve a run-local note number to its durable provenance ID."""

        return self._note_ids.get(local_note_id)

    async def hydrate(self, notes: NotesStore) -> None:
        """Restore fetched evidence and notes before a resumed research run."""
        persistent_to_local: dict[str, Source] = {}
        for row in reversed(await self._store.research_sources(self._session_id, 500)):
            if row.status != "fetched":
                continue
            documents = await self._store.research_documents(row.id, 1)
            if not documents:
                continue
            document = documents[0]
            source = notes.register_source(
                row.url,
                document.content,
                title=row.title or None,
                meta=SourceMeta(
                    publisher=row.publisher,
                    author=row.author,
                    published_at=row.published_at,
                    kind=str(row.metadata.get("kind") or "web"),
                ),
            )
            self._source_ids[source.id] = row.id
            persistent_to_local[row.id] = source
        for note_row in reversed(
            await self._store.research_notes(self._session_id, 1_000)
        ):
            note_source = persistent_to_local.get(note_row.source_id)
            if note_source is not None:
                note = notes.add(
                    note_row.note,
                    note_source.url,
                    excerpt=note_row.excerpt,
                    locator=note_row.locator,
                    question=note_row.question or None,
                )
                self._note_ids[note.id] = note_row.id


__all__ = ["ResearchPersistence"]
