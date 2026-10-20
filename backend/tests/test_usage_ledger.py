"""Per-call usage and cost ledger (task 2.9).

Prices are USD per million tokens. A call's cost is its uncached input, its
cache reads and writes and its output, each at its own rate; a run, message or
conversation total is the sum of its calls.
"""

from __future__ import annotations

import sqlite3
import time
from decimal import Decimal
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket

from app.agent.factory import build_loop
from app.agent.loop import AgentLoop
from app.llm.mock_client import MockLLMClient
from app.memory.db import SessionStore, SessionStoreError
from app.settings.models import ProviderKind, ProviderProfile
from app.usage import (
    CallModel,
    ModelCallRecord,
    PriceRates,
    price_call,
    usage_totals,
)
from app.ws import _call_model, _Connection


def _record(**fields: object) -> ModelCallRecord:
    values: dict[str, object] = {
        "id": "call",
        "model": "m",
        "purpose": "conversation",
        "started_at": time.time(),
        "duration_ms": 1,
        "outcome": "completed",
    }
    values.update(fields)
    return ModelCallRecord.model_validate(values)


#: Rates of the shapes a provider reports, in USD per million tokens: flat,
#: with cache reads and writes, and tiered by prompt size.
PRICES: dict[str, PriceRates] = {
    "standard": PriceRates(
        input=Decimal("2"),
        output=Decimal("10"),
        cache_read=Decimal("0.1"),
        cache_write=Decimal("2.5"),
    ),
    "premium": PriceRates(
        input=Decimal("4"),
        output=Decimal("20"),
        cache_read=Decimal("0.2"),
        cache_write=Decimal("5"),
    ),
    "tiered": PriceRates(
        input=Decimal("0.1"),
        output=Decimal("0.5"),
        cache_read=Decimal("0.01"),
        cache_write=Decimal("0.125"),
        long_prompt_above=100_000,
        long_prompt=PriceRates(
            input=Decimal("0.5"),
            output=Decimal("2.5"),
            cache_read=Decimal("0.05"),
            cache_write=Decimal("0.625"),
        ),
    ),
}


def _cost(model: str, **fields: object) -> Decimal:
    record = _record(model=model, **fields)
    price_call(record, PRICES[model], "fixture")
    assert record.cost_usd is not None
    return Decimal(record.cost_usd)


def test_a_call_is_billed_for_input_and_output() -> None:
    cost = _cost("standard", prompt_tokens=1_000, completion_tokens=500)
    assert cost == Decimal("0.007")  # 1,000 x $2 + 500 x $10 per million


def test_cached_input_is_billed_at_its_own_rates() -> None:
    cost = _cost(
        "standard",
        prompt_tokens=10_000,
        cache_read_tokens=8_000,
        cache_write_tokens=1_000,
        completion_tokens=100,
    )
    # 1,000 uncached x $2 + 8,000 read x $0.10 + 1,000 written x $2.50
    # + 100 out x $10, per million tokens.
    assert cost == Decimal("0.0063")


def test_a_tiered_model_bills_the_whole_call_at_long_prompt_rates() -> None:
    at_limit = _cost("tiered", prompt_tokens=100_000, completion_tokens=0)
    past_limit = _cost("tiered", prompt_tokens=100_001, completion_tokens=0)
    assert at_limit == Decimal("0.01")  # 100,000 x $0.10
    assert past_limit == Decimal("0.0500005")  # 100,001 x $0.50
    cached = _cost(
        "tiered",
        prompt_tokens=150_000,
        cache_read_tokens=100_000,
        completion_tokens=1_000,
    )
    # Cached input counts toward the size: 50,000 x $0.50 + 100,000 x $0.05
    # + 1,000 x $2.50, per million tokens.
    assert cached == Decimal("0.0325")


def test_missing_usage_is_priced_from_the_estimate_and_says_so() -> None:
    record = _record(estimated_prompt_tokens=2_000, estimated_completion_tokens=100)
    price_call(record, PRICES["premium"], "fixture")
    assert record.cost_estimated
    assert Decimal(record.cost_usd or "nan") == Decimal("0.01")  # 2,000x4 + 100x20


@pytest.mark.parametrize(
    ("prices", "fields"),
    [
        # More cached than prompted: the counts are inconsistent.
        (
            PRICES["standard"],
            {"prompt_tokens": 10, "completion_tokens": 1, "cache_read_tokens": 20},
        ),
        # Cache reads with no cache price: any figure would be a guess.
        (
            PriceRates(input=Decimal(1), output=Decimal(1)),
            {"prompt_tokens": 10, "completion_tokens": 1, "cache_read_tokens": 5},
        ),
    ],
)
def test_a_cost_that_cannot_be_known_is_left_unknown(
    prices: PriceRates, fields: dict[str, int]
) -> None:
    record = _record(**fields)
    price_call(record, prices, "test")
    assert record.cost_usd is None


def test_a_saved_override_without_long_prompt_rates_still_loads() -> None:
    saved = {"input": "1", "output": "2", "cache_read": None, "cache_write": None}
    rates = PriceRates.model_validate(saved)
    assert rates.for_prompt(10**7) is rates
    tiered = PRICES["tiered"]
    assert PriceRates.model_validate_json(tiered.model_dump_json()) == tiered


def test_totals_sum_every_call_and_count_unknown_costs() -> None:
    first = _record(id="a", prompt_tokens=100, completion_tokens=10, cost_usd="0.5")
    second = _record(
        id="b",
        prompt_tokens=200,
        completion_tokens=20,
        reasoning_tokens=5,
        cost_usd="0.25",
    )
    unpriced = _record(id="c", estimated_prompt_tokens=7, estimated_completion_tokens=3)
    totals = usage_totals([first, second, unpriced])
    assert totals.calls == 3
    assert (totals.prompt_tokens, totals.completion_tokens) == (300, 30)
    assert totals.total_tokens == 330
    assert totals.reasoning_tokens == 5
    assert Decimal(totals.cost_usd) == Decimal("0.75")
    assert totals.unknown_cost_calls == 1
    assert (totals.unknown_usage_calls, totals.estimated_tokens) == (1, 10)


def _profile(kind: ProviderKind, model: str) -> ProviderProfile:
    return ProviderProfile(id="p1", name="Test", kind=kind, model=model)


def test_local_models_are_free_and_unpriced_models_stay_unknown() -> None:
    local = _call_model(_profile(ProviderKind.OLLAMA, "qwen"), None, None)
    assert local.price_source == "local"
    assert local.prices is not None and local.prices.input == 0
    # No discovered price and no override: never a guess from the name.
    unknown = _call_model(
        _profile(ProviderKind.OPENROUTER, "vendor/new-model"), None, None
    )
    assert unknown.prices is None and unknown.price_source == "unknown"


@pytest.mark.asyncio
@pytest.mark.usefixtures("scripted_headless")
async def test_a_multi_round_tool_run_records_and_sums_every_call(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "ledger.db")
    session_id = await store.create_session("chat")
    await store.create_run(session_id, "run-1", "turn-1")
    loop = build_loop(llm=MockLLMClient())  # one tool round, then an answer
    recorded: list[ModelCallRecord] = []

    async def record(call: ModelCallRecord) -> None:
        call.run_id, call.session_id = "run-1", session_id
        recorded.append(call)
        await store.record_model_call(call)

    loop.configure_accounting(
        CallModel(
            model="vendor/model",
            prices=PRICES["standard"],
            price_source="fixture",
        ),
        None,
        record,
    )
    [_ async for _ in loop.run_turn("please echo")]

    assert len(recorded) == 2
    assert all(call.cost_usd is not None for call in recorded)
    report = await store.usage_report(run_id="run-1")
    assert report.totals.calls == 2
    assert report.totals.prompt_tokens == sum(c.prompt_tokens or 0 for c in recorded)
    assert Decimal(report.totals.cost_usd) == sum(
        Decimal(c.cost_usd or "0") for c in recorded
    )
    by_session = await store.usage_report(session_id=session_id)
    assert by_session.totals == report.totals


@pytest.mark.asyncio
async def test_a_call_is_never_filed_under_another_conversations_run(
    tmp_path: Path,
) -> None:
    store = SessionStore(tmp_path / "ledger.db")
    mine = await store.create_session("chat")
    other = await store.create_session("chat")
    await store.create_run(mine, "run-1", "turn-1")
    with pytest.raises(SessionStoreError):
        await store.record_model_call(_record(run_id="run-1", session_id=other))


class _Socket:
    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []

    async def send_json(self, value: dict[str, Any]) -> None:
        self.events.append(value)


async def test_a_ledger_write_that_fails_does_not_fail_the_turn(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # B-075. Accounting runs after the model has answered. A locked or full
    # database at that moment raised through the turn, which then failed.
    store = SessionStore(tmp_path / "ledger.db")
    session_id = await store.create_session("chat", "Ledger")
    socket = _Socket()
    connection = _Connection(
        cast(WebSocket, socket),
        cast(AgentLoop, object()),
        store=store,
        session_id=session_id,
        audit_enabled=False,
    )
    run_id = connection.reserve_run_identity()
    await store.create_run(session_id, run_id, "turn-1", {"mode": "chat"})

    async def locked(_record: ModelCallRecord) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "record_model_call", locked)

    await connection.record_model_call(_record(prompt_tokens=10, completion_tokens=5))

    sent = [event for event in socket.events if event["type"] == "usage_cumulative"]
    assert len(sent) == 1
    assert sent[0]["payload"]["totals"]["calls"] == 1
