from __future__ import annotations

import pytest

from app.memory.db import SessionStore
from app.memory.research_adapter import ResearchPersistence
from app.tools.research.notes import NotesStore


@pytest.mark.asyncio
async def test_research_adapter_persists_and_hydrates_grounded_notes(tmp_path) -> None:
    store = SessionStore(tmp_path / "sessions.db")
    session_id = await store.create_session("research", "Evidence review")
    working = NotesStore()
    persistence = ResearchPersistence(store, session_id)
    persistence.begin_run("run-1", "What does the evidence show?")

    source = working.register_source(
        "https://example.com/evidence",
        "A bounded supporting excerpt appears in this source.",
        title="Evidence",
    )
    await persistence.persist_source(source, "text/plain")
    note = working.add(
        "The source contains bounded evidence.",
        source.url,
        excerpt="bounded supporting excerpt",
    )
    await persistence.persist_note(note)

    sources = await store.research_sources(session_id)
    saved_notes = await store.research_notes(session_id)
    assert len(sources) == 1
    assert sources[0].content_hash == source.content_hash
    assert len(saved_notes) == 1
    assert saved_notes[0].question == "What does the evidence show?"

    restored = NotesStore()
    resumed = ResearchPersistence(store, session_id)
    await resumed.hydrate(restored)
    assert restored.source_for(source.url) is not None
    assert restored.all()[0].text == note.text


@pytest.mark.asyncio
async def test_research_adapter_keeps_private_run_evidence_in_memory_only(
    tmp_path,
) -> None:
    store = SessionStore(tmp_path / "private-sessions.db")
    session_id = await store.create_session("research", "Private evidence")
    working = NotesStore()
    persistence = ResearchPersistence(store, session_id)
    persistence.begin_run(
        "private-run",
        "What does the private evidence show?",
        retain_history=False,
    )

    source = working.register_source(
        "https://example.com/private-evidence",
        "Sensitive supporting material.",
        title="Private evidence",
    )
    assert await persistence.persist_source(source, "text/plain") is None
    note = working.add(
        "The source contains sensitive evidence.",
        source.url,
        excerpt="Sensitive supporting material.",
    )
    assert await persistence.persist_note(note) is None

    assert working.source_for(source.url) is source
    assert working.all() == [note]
    assert await store.research_sources(session_id) == []
    assert await store.research_notes(session_id) == []
