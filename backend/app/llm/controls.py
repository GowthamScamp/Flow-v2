"""Shared, persistable reasoning controls without provider/settings dependencies."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ReasoningEffort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]


class ReasoningOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    effort: ReasoningEffort | None = None
    thinking_budget: int | None = Field(default=None, gt=0, le=1_000_000)

    @model_validator(mode="after")
    def exclusive_controls(self) -> ReasoningOptions:
        if self.effort is not None and self.thinking_budget is not None:
            raise ValueError("Choose reasoning effort or thinking budget, not both")
        return self
