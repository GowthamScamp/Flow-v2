"""Conservative translation of provider-owned model capability metadata."""

from __future__ import annotations

from typing import Any, cast

from ..settings.models import ProviderCapabilities
from .controls import ReasoningEffort

EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def reasoning_metadata(raw: dict[str, Any]) -> dict[str, Any]:
    metadata = raw.get("reasoning")
    if not isinstance(metadata, dict):
        return {}
    levels = None
    if "supported_efforts" in metadata:
        reported = metadata["supported_efforts"]
        if reported is None:
            levels = list(EFFORTS)
        elif isinstance(reported, list):
            levels = list(
                dict.fromkeys(
                    level
                    for level in reported
                    if isinstance(level, str) and level in EFFORTS
                )
            )
    mandatory = metadata.get("mandatory")
    mandatory = mandatory if isinstance(mandatory, bool) else None
    if levels is not None and mandatory is True:
        levels = [level for level in levels if level != "none"]
    budget = metadata.get("supports_max_tokens")
    return {
        "reasoning": True,
        "reasoning_efforts": levels,
        "reasoning_mandatory": mandatory,
        "thinking_budget": budget if isinstance(budget, bool) else None,
    }


def token_limit(value: object, *, context: bool = False) -> int | None:
    low, high = (1024, 10_000_000) if context else (1, 1_000_000)
    return value if type(value) is int and low <= value <= high else None


def supported(values: object, key: str) -> bool | None:
    field = values.get(key) if isinstance(values, dict) else None
    value = field.get("supported") if isinstance(field, dict) else None
    return value if isinstance(value, bool) else None


def anthropic_capabilities(raw: dict[str, Any]) -> ProviderCapabilities:
    fields = raw.get("capabilities")
    fields = fields if isinstance(fields, dict) else {}
    effort = fields.get("effort")
    thinking = fields.get("thinking")
    types = thinking.get("types") if isinstance(thinking, dict) else None
    levels = None
    if supported(fields, "effort") is not None:
        levels = [
            cast(ReasoningEffort, level)
            for level in EFFORTS
            if supported(effort, level) is True
        ]
    return ProviderCapabilities(
        vision=supported(fields, "image_input"),
        pdf=supported(fields, "pdf_input"),
        reasoning=supported(fields, "thinking"),
        json_mode=supported(fields, "structured_outputs"),
        reasoning_efforts=levels,
        thinking_budget=supported(types, "enabled"),
        context_window=token_limit(raw.get("max_input_tokens"), context=True),
        max_output_tokens=token_limit(raw.get("max_tokens")),
    )


def ollama_capabilities(payload: dict[str, Any]) -> ProviderCapabilities:
    names = payload.get("capabilities")
    caps = ProviderCapabilities.from_names(names if isinstance(names, list) else [])
    thinking = payload.get("thinking")
    values = thinking.get("values") if isinstance(thinking, dict) else None
    if isinstance(values, list):
        levels = [
            cast(ReasoningEffort, item)
            for item in values
            if isinstance(item, str) and item in EFFORTS
        ]
        if any(value is False for value in values) and "none" not in levels:
            levels.insert(0, "none")
        caps.reasoning_efforts = list(dict.fromkeys(levels))
        caps.reasoning = any(
            value is True or isinstance(value, str) for value in values
        )
    # Ollama's chat protocol accepts a boolean or named level, never a token budget.
    caps.thinking_budget = False
    caps.pdf = False
    return caps
