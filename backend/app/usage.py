"""Decimal price snapshots and a provider-neutral, content-free call ledger."""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PriceRates(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    input: Decimal = Field(ge=0, le=100_000)
    output: Decimal = Field(ge=0, le=100_000)
    cache_read: Decimal | None = Field(default=None, ge=0, le=100_000)
    cache_write: Decimal | None = Field(default=None, ge=0, le=100_000)
    # Some models bill a whole call at higher rates once its prompt, cached
    # input included, passes a size (Claude Haiku 5.5: over 100,000 tokens).
    long_prompt_above: int | None = Field(default=None, ge=1)
    long_prompt: PriceRates | None = None

    def for_prompt(self, prompt_tokens: int) -> PriceRates:
        """The rates that apply to a call whose prompt has this many tokens."""
        if (
            self.long_prompt is not None
            and self.long_prompt_above is not None
            and prompt_tokens > self.long_prompt_above
        ):
            return self.long_prompt
        return self


# USD per million tokens, dated snapshot of platform.claude.com/docs pricing.
# Unknown/new IDs require discovery or an explicit override, never name guessing.
ANTHROPIC_PRICES_DATE = "2026-10-13"
_HAIKU_4_5 = PriceRates(
    input=Decimal("1"),
    output=Decimal("5"),
    cache_read=Decimal("0.1"),
    cache_write=Decimal("1.25"),
)
ANTHROPIC_PRICES: dict[str, PriceRates] = {
    "claude-fable-5-1": PriceRates(
        input=Decimal("10"),
        output=Decimal("50"),
        cache_read=Decimal("0.25"),
        cache_write=Decimal("12.5"),
    ),
    "claude-opus-5-5": PriceRates(
        input=Decimal("4"),
        output=Decimal("20"),
        cache_read=Decimal("0.2"),
        cache_write=Decimal("5"),
    ),
    "claude-sonnet-5-5": PriceRates(
        input=Decimal("2"),
        output=Decimal("10"),
        cache_read=Decimal("0.1"),
        cache_write=Decimal("2.5"),
    ),
    "claude-haiku-5-5": PriceRates(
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
    # The alias resolves to the dated snapshot; both IDs bill the same.
    "claude-haiku-4-5": _HAIKU_4_5,
    "claude-haiku-4-5-20251001": _HAIKU_4_5,
}


#: What a model call was for, as the usage ledger books it.
CallPurpose = Literal["conversation", "compaction", "title", "worker", "evaluation"]


class ModelCallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    run_id: str | None = None
    session_id: str | None = None
    message_seq: int | None = None
    provider_id: str | None = None
    model: str
    purpose: CallPurpose
    started_at: float
    duration_ms: int = Field(ge=0)
    outcome: Literal["completed", "failed", "cancelled"]
    prompt_tokens: int | None = Field(default=None, ge=0)
    completion_tokens: int | None = Field(default=None, ge=0)
    reasoning_tokens: int | None = Field(default=None, ge=0)
    cache_read_tokens: int | None = Field(default=None, ge=0)
    cache_write_tokens: int | None = Field(default=None, ge=0)
    estimated_prompt_tokens: int = Field(default=0, ge=0)
    estimated_completion_tokens: int = Field(default=0, ge=0)
    cost_usd: str | None = None
    cost_estimated: bool = False
    price_source: str = "unknown"
    prices: PriceRates | None = None


class CallModel(BaseModel):
    model_config = ConfigDict(frozen=True)
    provider_id: str | None = None
    model: str = "unknown"
    token_kind: str = "unknown"
    prices: PriceRates | None = None
    price_source: str = "unknown"


class UsageTotals(BaseModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    reasoning_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    estimated_tokens: int = 0
    unknown_usage_calls: int = 0
    cost_usd: str = "0"
    unknown_cost_calls: int = 0
    cost_estimated: bool = False


class UsageReport(BaseModel):
    totals: UsageTotals
    calls: list[ModelCallRecord]
    has_more: bool = False


def price_call(record: ModelCallRecord, prices: PriceRates | None, source: str) -> None:
    record.prices, record.price_source = prices, source
    if prices is None:
        return
    prompt = record.prompt_tokens
    completion = record.completion_tokens
    record.cost_estimated = prompt is None or completion is None
    prompt = record.estimated_prompt_tokens if prompt is None else prompt
    completion = (
        record.estimated_completion_tokens if completion is None else completion
    )
    read, write = record.cache_read_tokens or 0, record.cache_write_tokens or 0
    if read + write > prompt:
        return
    prices = prices.for_prompt(prompt)
    if (read > 0 and prices.cache_read is None) or (
        write > 0 and prices.cache_write is None
    ):
        return
    # Prompt counts include cached input in the normalized provider contract.
    cost = Decimal(max(0, prompt - read - write)) * prices.input
    cost += Decimal(completion) * prices.output
    cost += Decimal(read) * (prices.cache_read or Decimal(0))
    cost += Decimal(write) * (prices.cache_write or Decimal(0))
    # Reasoning is already part of completion tokens; never bill it twice.
    record.cost_usd = str(cost / Decimal(1_000_000))


def usage_totals(records: Iterable[ModelCallRecord]) -> UsageTotals:
    totals = UsageTotals()
    cost = Decimal(0)
    for record in records:
        totals.calls += 1
        totals.prompt_tokens += record.prompt_tokens or 0
        totals.completion_tokens += record.completion_tokens or 0
        for name in ("reasoning_tokens", "cache_read_tokens", "cache_write_tokens"):
            value = getattr(record, name)
            if value is not None:
                setattr(totals, name, (getattr(totals, name) or 0) + value)
        if record.prompt_tokens is None or record.completion_tokens is None:
            totals.unknown_usage_calls += 1
            totals.estimated_tokens += (
                record.estimated_prompt_tokens if record.prompt_tokens is None else 0
            ) + (
                record.estimated_completion_tokens
                if record.completion_tokens is None
                else 0
            )
        if record.cost_usd is None:
            totals.unknown_cost_calls += 1
        else:
            cost += Decimal(record.cost_usd)
        totals.cost_estimated |= record.cost_estimated
    totals.cost_usd = str(cost)
    totals.total_tokens = totals.prompt_tokens + totals.completion_tokens
    return totals
