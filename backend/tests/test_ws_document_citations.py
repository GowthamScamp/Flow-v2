"""Cited library documents streamed to the chat transcript.

Chat retrieval was invisible: the model called ``search_documents``, answered
from a passage, and nothing on screen said which of the user's own files the
answer rested on. Research had solved the same problem with
``research_source_added``; this is the equivalent for documents, and
deliberately *not* the same frame — a research source is a URL persisted into
the session's source table, and a library document is neither.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.agent.events import ToolCall
from app.llm.mock_client import MockLLMClient, MockTurn
from app.memory.db import SessionStore
from app.rag.service import LibraryHit
from app.settings import MemorySecretStore, ProviderProfileCreate


class _Library:
    """A library that always finds the same two passages from one document."""

    def __init__(self, hits: list[LibraryHit]) -> None:
        self._hits = hits
        self.queries: list[str] = []

    async def search(self, query: str, *, limit: int = 5):
        self.queries.append(query)
        return self._hits[:limit]


def _hit(document_id: str, title: str, text: str) -> LibraryHit:
    return LibraryHit(document_id=document_id, title=title, text=text, distance=0.1)


def _search_turn(call_id: str, query: str) -> MockTurn:
    return MockTurn(
        tool_calls=[
            ToolCall(
                id=call_id,
                name="search_documents",
                arguments='{"query": "' + query + '"}',
            )
        ]
    )


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("OPEN_FRIDAY_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("OPEN_FRIDAY_ENABLE_DEMOS", raising=False)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    services.reset_services()

    import app.ws as ws_module

    service = services.get_settings_service()
    service.create_provider(
        ProviderProfileCreate(
            id="local-model",
            name="Local model",
            kind="ollama",
            model="tool-model",
            capabilities={"tool_calling": True},
        )
    )
    yield ws_module, service, config_module.config
    services.reset_services()


def _session(service, cfg) -> str:
    provider = service.get_provider_profile("local-model")
    return asyncio.run(
        SessionStore(cfg.db_path).create_session(
            "chat",
            "Asking about a document",
            provider_profile_id=provider.id,
            provider_snapshot=provider.model_dump(mode="json", exclude={"secret_ref"}),
            permission_snapshot={"mode": "supervised"},
        )
    )


def _drive(ws_module, monkeypatch, library, session_id, turns, prompts):
    monkeypatch.setattr(
        ws_module, "build_provider_client", lambda *a, **k: MockLLMClient(turns)
    )
    monkeypatch.setattr(ws_module, "get_library_service", lambda store: library)

    from app.main import app

    collected = []
    with TestClient(app) as client:
        with client.websocket_connect(
            f"/api/v2/ws?session_id={session_id}",
            subprotocols=["friday.v2", "friday.auth.launch-token"],
        ) as socket:
            collected.append(socket.receive_json())
            for prompt in prompts:
                socket.send_json({"type": "prompt", "text": prompt})
                while True:
                    event = socket.receive_json()
                    collected.append(event)
                    if event["type"] == "run_completed":
                        break
    return collected


def test_a_cited_document_reaches_the_transcript(runtime, monkeypatch):
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)
    library = _Library(
        [_hit("doc-1", "Employee Handbook.pdf", "Leave accrues monthly.")]
    )

    events = _drive(
        ws_module,
        monkeypatch,
        library,
        session_id,
        [_search_turn("call-1", "leave policy"), MockTurn(text="Monthly.")],
        ["How does leave accrue?"],
    )

    cited = [e for e in events if e["type"] == "document_citation_added"]
    assert len(cited) == 1, [e["type"] for e in events]
    payload = cited[0]["payload"]
    assert payload["document_id"] == "doc-1"
    assert payload["title"] == "Employee Handbook.pdf"
    assert payload["ordinal"] == 1
    # Correlated to the call that produced it, so the chip can sit under it.
    assert payload["tool_call_id"]


def test_one_document_is_cited_once_however_many_passages_match(runtime, monkeypatch):
    # Five passages from one handbook are one source, not five.
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)
    library = _Library(
        [
            _hit("doc-1", "Employee Handbook.pdf", "Leave accrues monthly."),
            _hit("doc-1", "Employee Handbook.pdf", "Unused leave rolls over."),
            _hit("doc-1", "Employee Handbook.pdf", "Leave is requested in advance."),
        ]
    )

    events = _drive(
        ws_module,
        monkeypatch,
        library,
        session_id,
        [_search_turn("call-1", "leave policy"), MockTurn(text="Monthly.")],
        ["How does leave accrue?"],
    )

    assert len([e for e in events if e["type"] == "document_citation_added"]) == 1


def test_distinct_documents_get_distinct_ordinals(runtime, monkeypatch):
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)
    library = _Library(
        [
            _hit("doc-1", "Employee Handbook.pdf", "Leave accrues monthly."),
            _hit("doc-2", "Contract.md", "Leave is statutory."),
        ]
    )

    events = _drive(
        ws_module,
        monkeypatch,
        library,
        session_id,
        [_search_turn("call-1", "leave policy"), MockTurn(text="Monthly.")],
        ["How does leave accrue?"],
    )

    cited = [e["payload"] for e in events if e["type"] == "document_citation_added"]
    assert [item["document_id"] for item in cited] == ["doc-1", "doc-2"]
    assert [item["ordinal"] for item in cited] == [1, 2]


def test_a_document_keeps_its_number_across_turns(runtime, monkeypatch):
    # The reader has already learned that [1] is the handbook. Renumbering it
    # on the next question would make the transcript's own citations disagree.
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)
    library = _Library(
        [_hit("doc-1", "Employee Handbook.pdf", "Leave accrues monthly.")]
    )

    events = _drive(
        ws_module,
        monkeypatch,
        library,
        session_id,
        [
            _search_turn("call-1", "leave policy"),
            MockTurn(text="Monthly."),
            _search_turn("call-2", "carry over"),
            MockTurn(text="It rolls over."),
        ],
        ["How does leave accrue?", "Does it carry over?"],
    )

    cited = [e["payload"] for e in events if e["type"] == "document_citation_added"]
    assert len(cited) == 2
    assert [item["ordinal"] for item in cited] == [1, 1]


def test_the_answer_survives_a_failed_announcement(runtime, monkeypatch):
    # The chip is a convenience; the passages are the result. A transport
    # problem while announcing must not cost the user their answer.
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)
    library = _Library(
        [_hit("doc-1", "Employee Handbook.pdf", "Leave accrues monthly.")]
    )

    async def _explode(self, document_id: str, title: str) -> None:
        raise RuntimeError("socket went away")

    monkeypatch.setattr(
        ws_module._Connection, "announce_document_citation", _explode, raising=True
    )

    events = _drive(
        ws_module,
        monkeypatch,
        library,
        session_id,
        [_search_turn("call-1", "leave policy"), MockTurn(text="Monthly.")],
        ["How does leave accrue?"],
    )

    completed = [
        e
        for e in events
        if e["type"] == "tool_completed" and e["payload"]["name"] == "search_documents"
    ]
    assert completed, [e["type"] for e in events]
    assert completed[0]["payload"]["ok"] is True
    assert any("Leave accrues monthly" in str(e["payload"]) for e in events)
    assert [e for e in events if e["type"] == "run_completed"]
    assert not [e for e in events if e["type"] == "document_citation_added"]
