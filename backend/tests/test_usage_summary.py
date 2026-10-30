"""Settings → Usage: tokens by conversation mode, local and API apart.

Usage and cost left the conversation; this is where they are read now. Ollama
and OpenRouter are two separate breakdowns, never one total, and each shows
chat, coding and research as shares of its own tokens.
"""

from __future__ import annotations

import asyncio
import time
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config as config_module
from app import services
from app.agent.factory import build_loop
from app.llm.mock_client import MockLLMClient
from app.main import app
from app.memory.db import SessionStore
from app.settings import MemorySecretStore
from app.usage import (
    CallModel,
    ModelCallRecord,
    provider_of,
    shares,
    summarize_usage,
)


def _call(call_id: str, **fields: object) -> ModelCallRecord:
    values: dict[str, object] = {
        "id": call_id,
        "model": "m",
        "purpose": "conversation",
        "started_at": time.time(),
        "duration_ms": 1,
        "outcome": "completed",
        "prompt_tokens": 0,
        "completion_tokens": 0,
    }
    values.update(fields)
    return ModelCallRecord.model_validate(values)


def test_shares_are_whole_percentages_that_sum_to_100():
    assert shares([1, 1, 1]) == [34, 33, 33]
    assert shares([2, 1, 0]) == [67, 33, 0]
    assert shares([0, 0, 0]) == [0, 0, 0]
    assert sum(shares([7, 13, 29])) == 100


def test_a_call_says_where_it_ran_and_an_older_one_asks_its_profile():
    kinds = {"local": "ollama", "cloud": "openrouter"}

    assert provider_of(_call("a", provider_kind="openrouter"), kinds) == "openrouter"
    assert provider_of(_call("b", provider_id="local"), kinds) == "ollama"
    assert provider_of(_call("c", provider_id="cloud"), kinds) == "openrouter"
    # The profile is gone: only a call priced as local is known to be local.
    assert provider_of(_call("d", provider_id="gone", price_source="local"), {}) == (
        "ollama"
    )
    assert provider_of(_call("e", provider_id="gone"), {}) is None


def test_local_and_api_are_summed_apart_with_each_modes_share():
    rows = [
        (
            _call(
                "1", provider_kind="ollama", prompt_tokens=300, completion_tokens=100
            ),
            "chat",
        ),
        (
            _call(
                "2", provider_kind="ollama", prompt_tokens=500, completion_tokens=100
            ),
            "coding",
        ),
        (
            _call(
                "3",
                provider_kind="openrouter",
                prompt_tokens=None,
                completion_tokens=None,
                estimated_prompt_tokens=80,
                estimated_completion_tokens=20,
                cost_usd="0.25",
            ),
            "research",
        ),
        (_call("4", provider_kind="openrouter", completion_tokens=100), "research"),
        (_call("5", provider_id="gone"), "chat"),
        (_call("6", provider_kind="ollama", prompt_tokens=999), "skeleton"),
    ]

    summary = summarize_usage(rows, kinds={}, period="all", since=None)

    local = {item.mode: item for item in summary.local.modes}
    assert summary.local.tokens == 1_000
    assert (local["chat"].tokens, local["chat"].percent) == (400, 40)
    assert (local["coding"].tokens, local["coding"].percent) == (600, 60)
    assert local["research"].percent == 0
    api = {item.mode: item for item in summary.api.modes}
    assert summary.api.calls == 2
    assert api["research"].tokens == 200
    assert api["research"].percent == 100
    assert summary.api.estimated_tokens == 100
    assert Decimal(summary.api.cost_usd) == Decimal("0.25")
    assert summary.api.unknown_cost_calls == 1
    assert summary.unattributed_calls == 1


@pytest.mark.asyncio
async def test_the_store_reads_calls_with_their_conversations_mode(tmp_path: Path):
    store = SessionStore(tmp_path / "usage.db")
    chat = await store.create_session("chat")
    coding = await store.create_session("coding")
    await store.create_run(chat, "run-chat", "turn-1")
    await store.create_run(coding, "run-coding", "turn-1")
    old = time.time() - 40 * 86_400
    await store.record_model_call(
        _call(
            "old",
            run_id="run-chat",
            session_id=chat,
            provider_kind="ollama",
            prompt_tokens=50,
            started_at=old,
        )
    )
    await store.record_model_call(
        _call(
            "new",
            run_id="run-coding",
            session_id=coding,
            provider_kind="ollama",
            prompt_tokens=150,
        )
    )

    everything = await store.usage_summary(period="all", since=None, kinds={})
    recent = await store.usage_summary(
        period="30d", since=time.time() - 30 * 86_400, kinds={}
    )

    assert everything.local.tokens == 200
    assert {item.mode: item.percent for item in everything.local.modes} == {
        "chat": 25,
        "coding": 75,
        "research": 0,
    }
    assert recent.local.tokens == 150
    assert recent.local.modes[1].percent == 100


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_the_loop_stamps_each_call_with_where_it_ran(tmp_path: Path):
    loop = build_loop(llm=MockLLMClient())
    recorded: list[ModelCallRecord] = []

    async def record(call: ModelCallRecord) -> None:
        recorded.append(call)

    loop.configure_accounting(CallModel(model="m", token_kind="ollama"), None, record)
    [_ async for _ in loop.run_turn("please echo")]

    assert recorded
    assert {call.provider_kind for call in recorded} == {"ollama"}


@pytest.fixture
def usage_client(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setattr(
        config_module,
        "config",
        config_module.config.model_copy(update={"data_dir": data_dir}),
    )
    monkeypatch.setattr(services, "build_secret_store", lambda: MemorySecretStore())
    monkeypatch.setenv("FLOW_AUTH_TOKEN", "usage-token")
    services.reset_services()
    with TestClient(app, headers={"Authorization": "Bearer usage-token"}) as client:
        yield client
    services.reset_services()


def test_the_usage_page_endpoint_splits_local_and_api(usage_client):
    created = usage_client.post(
        "/api/v1/providers",
        json={"id": "local", "name": "Ollama", "kind": "ollama", "model": "m"},
    )
    assert created.status_code == 201, created.text

    empty = usage_client.get("/api/v1/usage/summary").json()
    assert empty["period"] == "30d"
    assert empty["local"]["tokens"] == empty["api"]["tokens"] == 0
    assert [item["mode"] for item in empty["local"]["modes"]] == [
        "chat",
        "coding",
        "research",
    ]
    assert usage_client.get("/api/v1/usage/summary?period=year").status_code == 422


async def _delivered(store: SessionStore, run_id: str, record: object) -> None:
    session = await store.create_session("research", run_id)
    await store.save_research_run(
        run_id,
        session,
        stage="delivered",
        state={"question": "q", "record": record},
    )


def test_research_runs_are_listed_with_their_time_and_credits(usage_client):
    store = SessionStore(config_module.config.db_path)

    async def seed() -> None:
        await _delivered(
            store,
            "r1",
            {
                "mode": "standard",
                "format": "chat",
                "took_s": 48.2,
                "budget_s": 60,
                "credits": 4,
                "searches": 3,
                "extracts": 1,
                "sources": 6,
                "grounded": True,
                "deadlines": ["evidence"],
            },
        )
        await _delivered(
            store,
            "r2",
            {
                "mode": "deep",
                "format": "detailed",
                "took_s": 181.0,
                "budget_s": 180,
                "credits": 21,
                "searches": 12,
                "extracts": 3,
                "sources": 14,
                "grounded": True,
                "deadlines": [],
            },
        )
        # A run delivered before runs kept a record is left out, not an error.
        await _delivered(store, "r0", None)

    asyncio.run(seed())
    body = usage_client.get("/api/v1/usage/research-runs").json()

    assert [run["run_id"] for run in body["runs"]] == ["r2", "r1"]
    assert body["runs"][1]["deadlines"] == ["evidence"]
    assert body["modes"] == [
        {
            "mode": "standard",
            "runs": 1,
            "credits": 4,
            "searches": 3,
            "extracts": 1,
            "average_s": 48.2,
            "over_time": 0,
        },
        {
            "mode": "deep",
            "runs": 1,
            "credits": 21,
            "searches": 12,
            "extracts": 3,
            "average_s": 181.0,
            "over_time": 1,
        },
    ]
