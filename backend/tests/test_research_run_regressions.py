from __future__ import annotations

import pytest

from app.agent.events import ChatMessage
from app.agent.factory import build_loop
from app.memory.db import SessionStore
from app.memory.research_adapter import ResearchPersistence
from app.research.pipeline import ReportSource, ResearchReport
from app.tools.research.notes import NotesStore
from app.ws import _Connection


class _RecordingSocket:
    def __init__(self) -> None:
        self.events: list[dict] = []

    async def send_json(self, value: dict) -> None:
        self.events.append(value)


async def _research_connection(tmp_path, report: str):
    socket = _RecordingSocket()
    store = SessionStore(tmp_path / "research.db")
    session_id = await store.create_session("research")
    await store.create_run(session_id, "run-1", "turn-1", {})
    loop = build_loop()
    loop.history.append(ChatMessage(role="assistant", content=report))
    notes = NotesStore()
    notes.begin_run()
    source = notes.register_source("https://example.com/evidence", "supporting excerpt")
    notes.add("Supported claim", source.url, excerpt="supporting excerpt")
    connection = _Connection(
        socket,
        loop,
        store=store,
        session_id=session_id,
        mode="research",
        research_notes=notes,
    )
    connection._identity.run_id = "run-1"
    connection._identity.turn_id = "turn-1"
    connection._synthesis_used = True
    connection._message_text = [report]
    return connection, socket, store, session_id


@pytest.mark.asyncio
@pytest.mark.parametrize("report", ["Claim without citation", "Claim [2]"])
@pytest.mark.usefixtures("scripted_headless")
async def test_invalid_final_report_fails_once_without_artifact(tmp_path, report):
    connection, socket, store, session_id = await _research_connection(tmp_path, report)

    for _ in range(2):
        await connection._complete_run(
            status="completed", outcome="success", stopped=False
        )

    terminals = [event for event in socket.events if event["type"] == "run_completed"]
    assert len(terminals) == 1
    assert terminals[0]["payload"]["status"] == "failed"
    assert terminals[0]["payload"]["error_code"] == "citation_validation_failed"
    errors = [event for event in socket.events if event["type"] == "error"]
    assert [event["payload"]["code"] for event in errors] == [
        "citation_validation_failed"
    ]
    assert not [
        event for event in socket.events if event["type"] == "artifact_upserted"
    ]
    assert (await store.runs(session_id))[0].status == "failed"
    assert await store.artifacts(session_id) == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_valid_cited_report_persists_artifact_before_single_terminal(tmp_path):
    report = "# Findings\n\nThe evidence supports the claim [1]."
    connection, socket, store, session_id = await _research_connection(tmp_path, report)
    await connection._complete_run(status="completed", outcome="success", stopped=False)

    types = [event["type"] for event in socket.events]
    assert types.count("run_completed") == 1
    assert types.index("artifact_upserted") < types.index("run_completed")
    terminal = next(
        event for event in socket.events if event["type"] == "run_completed"
    )
    assert terminal["payload"]["status"] == "completed"
    artifact = (await store.artifacts(session_id))[0]
    assert artifact.content == report
    assert artifact.metadata == {
        "format": "markdown",
        "grounded": True,
        "citations_validated": True,
        "source_count": 1,
        "citation_numbers": [1],
    }


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_valid_report_persists_structured_citations_to_fetched_evidence(tmp_path):
    report = (
        "# Findings\n\nThe fetched evidence "
        "supports the claim [1].\n\n## Sources\n[1] "
        "https://example.com/evidence"
    )
    socket = _RecordingSocket()
    store = SessionStore(tmp_path / "structured-citations.db")
    session_id = await store.create_session("research")
    await store.create_run(session_id, "run-citations", "turn-citations", {})
    loop = build_loop()
    loop.history.append(ChatMessage(role="assistant", content=report))
    notes = NotesStore()
    persistence = ResearchPersistence(store, session_id)
    persistence.begin_run("run-citations", "What does the evidence support?")
    notes.begin_run()
    source = notes.register_source(
        "https://example.com/evidence",
        "The fetched evidence supports the claim.",
    )
    persisted_source = await persistence.persist_source(source, "text/plain")
    note = notes.add(
        "The evidence supports the claim.",
        source.url,
        excerpt="The fetched evidence supports the claim.",
    )
    persisted_note = await persistence.persist_note(note)
    connection = _Connection(
        socket,
        loop,
        store=store,
        session_id=session_id,
        mode="research",
        research_notes=notes,
        research_persistence=persistence,
    )
    connection._identity.run_id = "run-citations"
    connection._identity.turn_id = "turn-citations"
    connection._synthesis_used = True
    connection._message_text = [report]

    await connection._complete_run(status="completed", outcome="success", stopped=False)

    artifact = (await store.artifacts(session_id))[0]
    citations = await store.citations(artifact.id)
    assert len(citations) == 1
    assert citations[0].citation_number == 1
    assert citations[0].source_id == persisted_source.id
    assert citations[0].note_id == persisted_note.id
    assert citations[0].claim_text == "The fetched evidence supports the claim."
    assert artifact.metadata["citation_sources"] == [
        {"number": 1, "source_id": persisted_source.id}
    ]


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_report_persistence_failure_still_emits_one_terminal(
    tmp_path, monkeypatch
):
    connection, socket, store, session_id = await _research_connection(
        tmp_path, "A grounded claim [1]."
    )

    async def fail_artifact(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(store, "upsert_artifact", fail_artifact)
    await connection._complete_run(status="completed", outcome="success", stopped=False)

    terminals = [event for event in socket.events if event["type"] == "run_completed"]
    assert len(terminals) == 1
    assert terminals[0]["payload"]["status"] == "failed"
    assert terminals[0]["payload"]["error_code"] == "artifact_persistence_failed"
    assert (await store.runs(session_id))[0].status == "failed"


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
@pytest.mark.parametrize("path", ["synthesize", "pipeline"])
async def test_each_citation_opens_the_passage_behind_its_own_sentence(tmp_path, path):
    """Every [1] opened the page's first excerpt, whatever its sentence said."""

    first = "The bridge opened to traffic in 1932."
    second = "Its main span measures 503 metres."
    report = (
        f"# Findings\n\n- {first[:-1]} [1].\n- {second[:-1]} [1]."
        "\n\n## Sources\n[1] https://example.com/bridge"
    )
    store = SessionStore(tmp_path / "passages.db")
    session_id = await store.create_session("research")
    await store.create_run(session_id, "run-1", "turn-1", {})
    loop = build_loop()
    loop.history.append(ChatMessage(role="assistant", content=report))
    notes = NotesStore()
    persistence = ResearchPersistence(store, session_id)
    persistence.begin_run("run-1", "Tell me about the bridge")
    notes.begin_run()
    source = notes.register_source("https://example.com/bridge", f"{first} {second}")
    await persistence.persist_source(source, "text/plain")
    kept = [
        await persistence.persist_note(notes.add(text, source.url, excerpt=text))
        for text in (first, second)
    ]
    connection = _Connection(
        _RecordingSocket(),
        loop,
        store=store,
        session_id=session_id,
        mode="research",
        research_notes=notes,
        research_persistence=persistence,
    )
    connection._identity.run_id = "run-1"
    connection._identity.turn_id = "turn-1"
    connection._synthesis_used = True
    connection._message_text = [report]

    if path == "pipeline":
        await connection._persist_pipeline_report(
            ResearchReport(
                markdown=report,
                sources=[ReportSource(1, source.url, "The bridge", source.id)],
                verification={},
                grounded=True,
                limited_sources=False,
                basis="externally_verified",
            )
        )
    else:
        await connection._complete_run(
            status="completed", outcome="success", stopped=False
        )

    artifact = (await store.artifacts(session_id))[0]
    citations = await store.citations(artifact.id)
    # Matched by sentence: the store does not keep the order they were cited in.
    assert len(citations) == 2
    opened = {("1932" in (item.claim_text or "")): item.note_id for item in citations}
    assert opened == {True: kept[0].id, False: kept[1].id}
