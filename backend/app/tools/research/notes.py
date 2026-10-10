"""Source-aware in-memory research notes and fetched-source registry."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit


def _alias_key(value: str) -> str:
    """The comparable form of a source reference.

    fetch_page validates a URL into its normalized spelling, so a page fetched
    as ``https://example.com`` is registered as ``https://example.com/`` -- and
    a model that then noted it under the URL it had actually requested was told
    the source "was not fetched in this research run". Scheme and host case, an
    empty path, and a fragment do not change which document is meant.
    """

    value = value.strip()
    try:
        parts = urlsplit(value)
    except ValueError:
        return value
    if parts.scheme.lower() not in {"http", "https"} or not parts.netloc:
        return value
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, "")
    )


@dataclass(frozen=True)
class SourceMeta:
    """What is known about who published a source and when."""

    publisher: str | None = None
    author: str | None = None
    published_at: str | None = None
    #: ``web``, ``paper``, ``encyclopedia``, ``library``...
    kind: str = "web"


@dataclass(frozen=True)
class Source:
    id: int
    url: str
    title: str | None
    content: str
    content_hash: str
    meta: SourceMeta = field(default_factory=SourceMeta)


@dataclass
class Note:
    id: int
    #: The claim, in the researcher's words.
    text: str
    source: str
    excerpt: str | None = None
    source_id: int | None = None
    #: Where in the source: a heading, page or section, when known.
    locator: str | None = None
    #: The sub-question this note answers.
    question: str | None = None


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
        meta: SourceMeta | None = None,
    ) -> Source:
        key = url.strip()
        existing = self.source_for(key)
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if existing is None and content.strip():
            # The same document at another address (a mirror, a redirect the
            # page did not declare) is one source with one citation number.
            existing = next(
                (item for item in self._sources if item.content_hash == digest), None
            )
            if existing is not None:
                aliases = [*(aliases or []), key]
                key = existing.url
        if existing is None:
            source = Source(
                id=len(self._sources) + 1,
                url=key,
                title=title,
                content=content,
                content_hash=digest,
                meta=meta or SourceMeta(),
            )
            self._sources.append(source)
        else:
            source = Source(
                existing.id,
                key,
                title or existing.title,
                content,
                digest,
                meta or existing.meta,
            )
            self._sources[source.id - 1] = source
        for alias in [key, *(aliases or [])]:
            self._source_aliases[_alias_key(alias)] = source.id
        if self._run_started:
            self._run_source_ids.add(source.id)
        return source

    def source_for(self, value: str) -> Source | None:
        source_id = self._source_aliases.get(_alias_key(value))
        if source_id is None:
            return None
        return self._sources[source_id - 1]

    def add(
        self,
        text: str,
        source: str,
        *,
        excerpt: str | None = None,
        locator: str | None = None,
        question: str | None = None,
    ) -> Note:
        registered = self.source_for(source)
        note = Note(
            id=len(self._notes) + 1,
            text=text.strip(),
            # The registered spelling, so one page noted under two equivalent
            # URLs stays one source with one citation number.
            source=registered.url if registered else source.strip(),
            excerpt=excerpt.strip() if excerpt else None,
            source_id=registered.id if registered else None,
            locator=locator.strip()[:200] if locator else None,
            question=question,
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

    def carry_forward(self, notes: list[Note]) -> None:
        """Make earlier, already-verified evidence citeable in this run.

        A follow-up question in the same conversation reuses what was found
        before: each note's excerpt was checked against its fetched source when
        it was saved, so it stays valid evidence without fetching again.
        """

        for note in notes:
            if note.source_id is not None:
                self._run_source_ids.add(note.source_id)
            self._run_note_ids.add(note.id)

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
