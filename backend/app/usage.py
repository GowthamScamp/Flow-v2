"""Decimal price snapshots and a provider-neutral, content-free call ledger."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field


class PriceRates(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)
    input: Decimal = Field(ge=0, le=100_000)
    output: Decimal = Field(ge=0, le=100_000)
    cache_read: Decimal | None = Field(default=None, ge=0, le=100_000)
    cache_write: Decimal | None = Field(default=None, ge=0, le=100_000)
    # Some models bill a whole call at higher rates once its prompt, cached
    # input included, passes a size.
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


#: What a model call was for, as the usage ledger books it.
CallPurpose = Literal["conversation", "compaction", "title", "worker", "evaluation"]

#: Where a call ran: on this computer (Ollama) or through an API (OpenRouter).
CallProvider = Literal["ollama", "openrouter"]

_PROVIDER_NAMED: dict[str, CallProvider] = {
    "ollama": "ollama",
    "openrouter": "openrouter",
}


def call_provider(kind: str) -> CallProvider | None:
    """The Usage page's name for a profile kind, or None for any other."""

    return _PROVIDER_NAMED.get(kind)


#: The conversation modes the Usage page breaks calls down by.
UsageMode = Literal["chat", "coding", "research"]
USAGE_MODES: tuple[UsageMode, ...] = get_args(UsageMode)
_MODE_NAMED: dict[str, UsageMode] = {mode: mode for mode in USAGE_MODES}

#: How far back the Usage page looks.
UsagePeriod = Literal["7d", "30d", "all"]
PERIOD_SECONDS: dict[UsagePeriod, float | None] = {
    "7d": 7 * 86_400.0,
    "30d": 30 * 86_400.0,
    "all": None,
}


class ModelCallRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    run_id: str | None = None
    session_id: str | None = None
    message_seq: int | None = None
    provider_id: str | None = None
    #: Set from the profile when the call is made. Calls recorded before it
    #: existed resolve through their profile (see ``provider_of``).
    provider_kind: CallProvider | None = None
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


# -- the Usage page --------------------------------------------------------------


class ModeUsage(BaseModel):
    mode: UsageMode
    calls: int = 0
    #: Prompt plus completion tokens, estimated where the provider gave none.
    tokens: int = 0
    #: This mode's share of the breakdown's tokens; the shares sum to 100.
    percent: int = 0


class UsageBreakdown(BaseModel):
    calls: int = 0
    tokens: int = 0
    #: The part of ``tokens`` that is an estimate.
    estimated_tokens: int = 0
    cost_usd: str = "0"
    unknown_cost_calls: int = 0
    modes: list[ModeUsage]


class UsageSummary(BaseModel):
    """Usage by conversation mode, local and API apart, for Settings → Usage."""

    period: UsagePeriod
    #: The earliest call counted (epoch seconds); None for all time.
    since: float | None = None
    local: UsageBreakdown
    api: UsageBreakdown
    #: Calls that could be placed under neither: their profile is gone and
    #: they predate the provider being recorded with each call.
    unattributed_calls: int = 0


class ResearchRunUsage(BaseModel):
    """One delivered research run (ADR-040), as Settings → Usage lists it.
    Kept with the run on this computer; never sent anywhere."""

    run_id: str
    session_id: str
    mode: str
    format: str
    took_s: float
    budget_s: float
    #: Tavily credits spent (searches and extracts), within the mode's cap.
    credits: int = 0
    searches: int = 0
    extracts: int = 0
    sources: int = 0
    grounded: bool = False
    #: Stages whose time ran out, so their fallback supplied the result.
    deadlines: list[str] = Field(default_factory=list)
    finished_at: float


class ResearchModeUsage(BaseModel):
    mode: str
    runs: int = 0
    credits: int = 0
    searches: int = 0
    extracts: int = 0
    average_s: float = 0.0
    #: Runs that took longer than their mode's time (a slow model's last word).
    over_time: int = 0


class ResearchUsage(BaseModel):
    """The latest research runs, newest first, and their totals by mode."""

    runs: list[ResearchRunUsage]
    modes: list[ResearchModeUsage]


def research_usage(runs: list[ResearchRunUsage]) -> ResearchUsage:
    modes: list[ResearchModeUsage] = []
    for mode in ("standard", "deep"):
        mine = [run for run in runs if run.mode == mode]
        if not mine:
            continue
        modes.append(
            ResearchModeUsage(
                mode=mode,
                runs=len(mine),
                credits=sum(run.credits for run in mine),
                searches=sum(run.searches for run in mine),
                extracts=sum(run.extracts for run in mine),
                average_s=round(sum(run.took_s for run in mine) / len(mine), 1),
                over_time=sum(1 for run in mine if run.took_s > run.budget_s),
            )
        )
    return ResearchUsage(runs=runs, modes=modes)


def call_tokens(record: ModelCallRecord) -> tuple[int, int]:
    """A call's tokens, and how many of them are estimated."""

    prompt = record.prompt_tokens
    completion = record.completion_tokens
    estimated = (record.estimated_prompt_tokens if prompt is None else 0) + (
        record.estimated_completion_tokens if completion is None else 0
    )
    return (prompt or 0) + (completion or 0) + estimated, estimated


def provider_of(
    record: ModelCallRecord, kinds: Mapping[str, str]
) -> CallProvider | None:
    """Where ``record`` ran, from the call itself or, for an older call, its profile."""

    if record.provider_kind is not None:
        return record.provider_kind
    kind = kinds.get(record.provider_id or "")
    if kind is None:
        # Its profile is gone. Only a local call is priced "local".
        return "ollama" if record.price_source == "local" else None
    return call_provider(kind)


def shares(values: list[int]) -> list[int]:
    """Whole percentages of ``values`` that sum to 100 (largest remainder)."""

    total = sum(values)
    if total <= 0:
        return [0 for _ in values]
    exact = [value * 100 / total for value in values]
    floors = [math.floor(value) for value in exact]
    order = sorted(
        range(len(values)), key=lambda index: exact[index] - floors[index], reverse=True
    )
    for index in order[: 100 - sum(floors)]:
        floors[index] += 1
    return floors


def summarize_usage(
    rows: Iterable[tuple[ModelCallRecord, str]],
    *,
    kinds: Mapping[str, str],
    period: UsagePeriod,
    since: float | None,
) -> UsageSummary:
    """Fold ``(call, conversation mode)`` rows into the Usage page's two breakdowns."""

    tallies: dict[CallProvider, dict[UsageMode, list[int]]] = {
        provider: {mode: [0, 0] for mode in USAGE_MODES}
        for provider in ("ollama", "openrouter")
    }
    estimated: dict[CallProvider, int] = {"ollama": 0, "openrouter": 0}
    cost: dict[CallProvider, Decimal] = {"ollama": Decimal(0), "openrouter": Decimal(0)}
    unpriced: dict[CallProvider, int] = {"ollama": 0, "openrouter": 0}
    unattributed = 0
    for record, mode_name in rows:
        mode = _MODE_NAMED.get(mode_name)
        if mode is None:
            continue
        provider = provider_of(record, kinds)
        if provider is None:
            unattributed += 1
            continue
        tokens, guessed = call_tokens(record)
        tally = tallies[provider][mode]
        tally[0] += 1
        tally[1] += tokens
        estimated[provider] += guessed
        if record.cost_usd is None:
            unpriced[provider] += 1
        else:
            cost[provider] += Decimal(record.cost_usd)

    def breakdown(provider: CallProvider) -> UsageBreakdown:
        counts = tallies[provider]
        percents = shares([counts[mode][1] for mode in USAGE_MODES])
        modes = [
            ModeUsage(
                mode=mode,
                calls=counts[mode][0],
                tokens=counts[mode][1],
                percent=percent,
            )
            for mode, percent in zip(USAGE_MODES, percents, strict=True)
        ]
        return UsageBreakdown(
            calls=sum(item.calls for item in modes),
            tokens=sum(item.tokens for item in modes),
            estimated_tokens=estimated[provider],
            cost_usd=str(cost[provider]),
            unknown_cost_calls=unpriced[provider],
            modes=modes,
        )

    return UsageSummary(
        period=period,
        since=since,
        local=breakdown("ollama"),
        api=breakdown("openrouter"),
        unattributed_calls=unattributed,
    )
