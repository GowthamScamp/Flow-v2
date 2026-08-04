"""Source-aware in-memory research notes and fetched-source registry."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Source:
    id: int
    url: str
    title: str | None
    content: str
    content_hash: str


@dataclass
class Note:
    id: int
    text: str
    source: str
    excerpt: str | None = None
    source_id: int | None = None


@dataclass
class NotesStore:
    _notes: list[Note] = field(default_factory=list)
    _sources: list[Source] = field(default_factory=list)
    _source_aliases: dict[str, int] = field(default_factory=dict)
    _run_started: bool = False
    _run_source_ids: set[int] = field(default_factory=set)
    _run_note_ids: set[int] = field(default_factory=set)

    def begin_run(self) -> None:
        """Start a fresh provenance boundary without discarding session research.

        Resumed sessions hydrate their source library and notes so the user can
        inspect earlier work.  Those records must not silently become evidence
        for a new report, however: a source is citeable only after this run has
        fetched it again, and synthesis only sees notes saved in this run.
        """

        self._run_started = True
        self._run_source_ids.clear()
        self._run_note_ids.clear()

    def register_source(
        self,
        url: str,
        content: str,
        *,
        title: str | None = None,
        aliases: list[str] | None = None,
    ) -> Source:
        key = url.strip()
        existing = self.source_for(key)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if existing is None:
            source = Source(
                id=len(self._sources) + 1,
                url=key,
                title=title,
                content=content,
                content_hash=digest,
            )
            self._sources.append(source)
        else:
            source = Source(existing.id, key, title, content, digest)
            self._sources[source.id - 1] = source
        for alias in [key, *(aliases or [])]:
            self._source_aliases[alias.strip()] = source.id
        if self._run_started:
            self._run_source_ids.add(source.id)
        return source

    def source_for(self, value: str) -> Source | None:
        source_id = self._source_aliases.get(value.strip())
        if source_id is None:
            return None
        return self._sources[source_id - 1]

    def add(self, text: str, source: str, *, excerpt: str | None = None) -> Note:
        registered = self.source_for(source)
        note = Note(
            id=len(self._notes) + 1,
            text=text.strip(),
            source=source.strip(),
            excerpt=excerpt.strip() if excerpt else None,
            source_id=registered.id if registered else None,
        )
        self._notes.append(note)
        if self._run_started:
            self._run_note_ids.add(note.id)
        return note

    def all(self) -> list[Note]:
        return list(self._notes)

    def sources(self) -> list[Source]:
        return list(self._sources)

    def run_notes(self) -> list[Note]:
        if not self._run_started:
            return self.all()
        return [note for note in self._notes if note.id in self._run_note_ids]

    def run_sources(self) -> list[Source]:
        if not self._run_started:
            return self.sources()
        return [source for source in self._sources if source.id in self._run_source_ids]

    def source_fetched_this_run(self, source: Source) -> bool:
        return not self._run_started or source.id in self._run_source_ids

    @property
    def grounding_active(self) -> bool:
        return bool(self._sources)

    def __len__(self) -> int:
        return len(self._notes)

    def unique_sources(self) -> list[str]:
        return self._unique_sources(self._notes)

    def run_unique_sources(self) -> list[str]:
        return self._unique_sources(self.run_notes())

    @staticmethod
    def _unique_sources(notes: list[Note]) -> list[str]:
        seen: list[str] = []
        for note in notes:
            if note.source and note.source not in seen:
                seen.append(note.source)
        return seen
