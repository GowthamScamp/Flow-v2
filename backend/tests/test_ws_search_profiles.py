"""Authenticated research WebSockets use only persisted search profiles."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.llm.mock_client import MockLLMClient, MockTurn
from app.memory.db import SessionStore
from app.search.base import SearchError
from app.settings import (
    MemorySecretStore,
    ProviderProfileCreate,
    SearchProfileCreate,
)


@pytest.fixture
def v1_runtime(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "launch-token")
    monkeypatch.delenv("FLOW_ENABLE_DEMOS", raising=False)
    monkeypatch.setattr(config_module, "config", config_module.load_config())
    secret_store = MemorySecretStore()
    monkeypatch.setattr(services, "build_secret_store", lambda: secret_store)
    services.reset_services()

    import app.ws as ws_module

    monkeypatch.setattr(
        ws_module,
        "build_provider_client",
        lambda *args, **kwargs: MockLLMClient([MockTurn(text="Research complete.")]),
    )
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


def _select_search(service, request: SearchProfileCreate) -> None:
    service.create_search_profile(request)
    settings = service.get_settings()
    settings.research.selected_search_profile_id = request.id
    service.save_settings(settings)


def _create_research_session(service, cfg) -> str:
    provider = service.get_provider_profile("local-model")
    return asyncio.run(
        SessionStore(cfg.db_path).create_session(
            "research",
            "Profile-backed research",
            provider_profile_id=provider.id,
            provider_snapshot=provider.model_dump(mode="json", exclude={"secret_ref"}),
            permission_snapshot={"mode": "supervised"},
        )
    )


def test_selected_search_runtime_reports_missing_disabled_and_missing_credentials(
    v1_runtime,
):
    ws_module, service, _ = v1_runtime

    with pytest.raises(SearchError, match="No search profile is selected"):
        ws_module._selected_search_runtime(service)

    _select_search(
        service,
        SearchProfileCreate(
            id="disabled-search",
            name="Disabled search",
            kind="searxng",
            base_url="http://127.0.0.1:8888",
            enabled=False,
        ),
    )
    with pytest.raises(SearchError, match="Enable it or choose another profile"):
        ws_module._selected_search_runtime(service)

    service.delete_search_profile("disabled-search")
    _select_search(
        service,
        SearchProfileCreate(
            id="tavily-no-key",
            name="Tavily without key",
            kind="tavily",
        ),
    )
    with pytest.raises(
        SearchError, match="API key is not configured or is unavailable"
    ):
        ws_module._selected_search_runtime(service)


def test_v1_research_ready_and_run_snapshot_use_selected_profile(v1_runtime):
    _, service, cfg = v1_runtime
    secret = "tvly-super-secret"
    _select_search(
        service,
        SearchProfileCreate(
            id="tavily-selected",
            name="Selected Tavily",
            kind="tavily",
            api_key=secret,
            max_results=17,
            timeout_seconds=9,
        ),
    )
    session_id = _create_research_session(service, cfg)

    from app.main import app

    with (
        TestClient(app) as client,
        client.websocket_connect(
            f"/api/v2/ws?session_id={session_id}",
            subprotocols=["flow.v2", "flow.auth.launch-token"],
        ) as socket,
    ):
        ready = socket.receive_json()
        assert ready["type"] == "ready"
        # The selected profile is the active head of the fallback chain.
        assert ready["payload"]["adapters"]["search"] == "auto:tavily"
        assert secret not in json.dumps(ready)

        socket.send_json(
            {
                "type": "prompt",
                "text": "Investigate the evidence.",
                "research": {"preset": "quick"},
                # Auto, so the run does not wait on Ask's approval (ADR-057).
                "web_search": "auto",
            }
        )
        while True:
            event = socket.receive_json()
            if event["type"] == "run_completed":
                assert event["payload"]["status"] == "completed"
                break

    runs = asyncio.run(SessionStore(cfg.db_path).runs(session_id))
    assert len(runs) == 1
    snapshot = runs[0].snapshot
    assert snapshot is not None
    assert snapshot["search_profile_id"] == "tavily-selected"
    assert snapshot["search_profile"]["kind"] == "tavily"
    assert snapshot["search_profile"]["max_results"] == 17
    serialized = json.dumps(snapshot)
    assert "secret_ref" not in serialized
    assert "api_key" not in serialized
    assert secret not in serialized


def test_v1_research_without_profile_uses_builtin_fallback_not_environment_or_mock(
    v1_runtime, monkeypatch
):
    _, service, cfg = v1_runtime
    monkeypatch.setenv("TAVILY_API_KEY", "environment-fallback-must-not-be-used")
    monkeypatch.setenv("FLOW_ENABLE_MOCK_SEARCH", "1")
    session_id = _create_research_session(service, cfg)

    from app.main import app

    with (
        TestClient(app) as client,
        client.websocket_connect(
            f"/api/v2/ws?session_id={session_id}",
            subprotocols=["flow.v2", "flow.auth.launch-token"],
        ) as socket,
    ):
        event = socket.receive_json()

    assert event["type"] == "ready"
    # Zero configuration now degrades to the built-in no-key DuckDuckGo chain —
    # never the environment Tavily key, never the mock.
    assert event["payload"]["adapters"]["search"] == "auto:duckduckgo"
    research = event["payload"]["research"]
    assert research["basis"] == "model_knowledge"
    assert research["web_search_available"] is True
    assert research["search_profile_id"] is None
    assert "DuckDuckGo fallback" in research["warning"]
    assert "environment-fallback-must-not-be-used" not in json.dumps(event)


def test_v1_research_without_profile_and_fallback_disabled_uses_model_knowledge(
    v1_runtime, monkeypatch
):
    _, service, cfg = v1_runtime
    monkeypatch.setenv("TAVILY_API_KEY", "environment-fallback-must-not-be-used")
    monkeypatch.setenv("FLOW_ENABLE_MOCK_SEARCH", "1")
    settings = service.get_settings()
    settings.research.fallback_enabled = False
    service.save_settings(settings)
    session_id = _create_research_session(service, cfg)

    from app.main import app

    with (
        TestClient(app) as client,
        client.websocket_connect(
            f"/api/v2/ws?session_id={session_id}",
            subprotocols=["flow.v2", "flow.auth.launch-token"],
        ) as socket,
    ):
        event = socket.receive_json()

    assert event["type"] == "ready"
    assert event["payload"]["adapters"]["search"] == "model-knowledge"
    assert event["payload"]["research"] == {
        "basis": "model_knowledge",
        "web_search_available": False,
        "search_profile_id": None,
        "warning": None,
        # No configured provider: key-free sources only (spec 7.7).
        "limited_sources": True,
        "resumable": None,
    }
    assert "environment-fallback-must-not-be-used" not in json.dumps(event)
