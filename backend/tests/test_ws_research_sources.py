"""Streamed research sources and search-fallback surfacing over the WebSocket.

Sources are persisted before they are sent, so a reconnect replays them from the
durable run log like any other frame — that replay path is asserted here too.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.agent.events import ToolCall
from app.memory.db import SessionStore
from app.search.base import SearchResult
from app.settings import MemorySecretStore, ProviderProfileCreate
from app.tools.research import fetch_page as fetch_page_module
from tests.research_fakes import ScriptedResearchModel


def _search(call_id: str, query: str) -> list[ToolCall]:
    """One worker turn that runs one web search."""

    return [
        ToolCall(id=call_id, name="web_search", arguments=f'{{"query": "{query}"}}')
    ]


def _fetch(call_id: str, url: str) -> list[ToolCall]:
    """One worker turn that reads one page."""

    return [ToolCall(id=call_id, name="fetch_page", arguments=f'{{"url": "{url}"}}')]


class _ResultProvider:
    """A plain engine: one result, which becomes a source once it is read."""

    name = "searxng"

    async def search(self, query: str, *, max_results: int = 5):
        return [
            SearchResult(
                title="Registered page",
                url="https://sources.example/one",
                snippet=(
                    "The claim holds according to this registered page, which "
                    "explains the claim in detail."
                ),
            )
        ]


PAGE = (
    "<html><head><title>Registered page</title></head><body><article>"
    + "<p>The claim holds, and this page explains why in detail.</p>" * 20
    + "</article></body></html>"
)


async def _fetched_page(url: str, *, timeout_s: float = 20.0):
    del timeout_s
    return fetch_page_module._Fetched(url, PAGE, "text/html")


class _SwitchingProvider:
    """Stands in for a FallbackSearchProvider that just changed member."""

    def __init__(self) -> None:
        self._switch: tuple[str, str] | None = ("tavily", "duckduckgo")

    @property
    def name(self) -> str:
        return "auto:duckduckgo"

    def consume_switch(self):
        switch, self._switch = self._switch, None
        return switch

    async def search(self, query: str, *, max_results: int = 5):
        return [
            SearchResult(
                title="Fallback hit", url="https://fallback.example/a", snippet="s"
            )
        ]


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("FLOW_ENABLE_DEMOS", raising=False)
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
            "research",
            "Streamed sources",
            provider_profile_id=provider.id,
            provider_snapshot=provider.model_dump(mode="json", exclude={"secret_ref"}),
            permission_snapshot={"mode": "supervised"},
        )
    )


def _drive(ws_module, monkeypatch, provider, session_id, prompt, worker_steps):
    model = ScriptedResearchModel(worker_steps)
    monkeypatch.setattr(ws_module, "build_provider_client", lambda *a, **k: model)
    monkeypatch.setattr(
        ws_module,
        "_optional_search_runtime",
        lambda service, research=None: (provider, None, None, "model_knowledge", None),
    )

    from app.main import app

    collected = []
    with (
        TestClient(app) as client,
        client.websocket_connect(
            f"/api/v2/ws?session_id={session_id}",
            subprotocols=["flow.v2", "flow.auth.launch-token"],
        ) as socket,
    ):
        collected.append(socket.receive_json())
        # Quick: no clarifying questions and no plan to approve. Web search on
        # Auto, as the chat box sends it: Ask (the default) would wait for an
        # approval of the search round (ADR-057).
        socket.send_json(
            {
                "type": "prompt",
                "text": prompt,
                "research": {"preset": "quick"},
                "web_search": "auto",
            }
        )
        while True:
            event = socket.receive_json()
            collected.append(event)
            if event["type"] == "run_completed":
                break
    return collected


def test_registered_sources_stream_to_the_client_and_replay(runtime, monkeypatch):
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)

    monkeypatch.setattr(fetch_page_module, "_fetch_network", _fetched_page)
    events = _drive(
        ws_module,
        monkeypatch,
        _ResultProvider(),
        session_id,
        "Investigate the claim.",
        [
            _search("call-1", "the claim"),
            _fetch("call-2", "https://sources.example/one"),
        ],
    )

    added = [e for e in events if e["type"] == "research_source_added"]
    assert len(added) == 1
    payload = added[0]["payload"]
    assert payload["url"] == "https://sources.example/one"
    assert payload["title"] == "Registered page"
    assert payload["ordinal"] == 1
    assert payload["source_id"]
    # Research's engine registers what its answer rests on; no tool call made
    # it, so it is not tied to one.

    # Persisted before it was sent: the durable run log replays it verbatim.
    run_id = added[0]["run_id"]
    stored = asyncio.run(
        SessionStore(cfg.db_path).run_events(run_id, after_sequence=-1)
    )
    replayed = [row for row in stored if row.event_type == "research_source_added"]
    assert len(replayed) == 1
    assert replayed[0].payload["payload"]["url"] == "https://sources.example/one"


def test_provider_fallback_is_reported_once_per_run(runtime, monkeypatch):
    ws_module, service, cfg = runtime
    session_id = _session(service, cfg)

    monkeypatch.setattr(fetch_page_module, "_fetch_network", _fetched_page)
    events = _drive(
        ws_module,
        monkeypatch,
        _SwitchingProvider(),
        session_id,
        "Search twice.",
        [_search("call-1", "one"), _search("call-2", "two")],
    )

    fallback_notices = [
        e
        for e in events
        if e["type"] == "notification"
        and "fell back" in e["payload"].get("message", "")
    ]
    assert len(fallback_notices) == 1
    assert fallback_notices[0]["payload"]["level"] == "warning"
    assert "tavily" in fallback_notices[0]["payload"]["message"]
    assert "duckduckgo" in fallback_notices[0]["payload"]["message"]

    # The capability chip must track the provider that actually answered.
    capability_updates = [e for e in events if e["type"] == "capabilities_updated"]
    assert capability_updates[-1]["payload"]["search"] == "auto:duckduckgo"
    assert capability_updates[-1]["payload"]["mode"] == "research"
