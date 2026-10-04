"""Strict public models for background work such as Ollama model pulls."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import Enum, StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..audit import redact_sensitive
from ..clock import utc_now


class OperationKind(StrEnum):
    __str__ = Enum.__str__
    OLLAMA_PULL = "ollama_pull"
    # Code-knowledge-graph build for a coding workspace. ``provider_id`` holds
    # the workspace profile id for these records; ``target`` is the workspace
    # directory name.
    GRAPH_BUILD = "graph_build"


class OperationStatus(StrEnum):
    __str__ = Enum.__str__
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


TERMINAL_OPERATION_STATUSES = {
    OperationStatus.SUCCEEDED,
    OperationStatus.FAILED,
    OperationStatus.CANCELLED,
    OperationStatus.INTERRUPTED,
}


class OperationRecord(BaseModel):
    model_config = ConfigDict(
        extra="forbid", validate_assignment=True, str_strip_whitespace=True
    )

    id: str = Field(
        default_factory=lambda: uuid.uuid4().hex, min_length=1, max_length=64
    )
    kind: OperationKind
    provider_id: str = Field(min_length=1, max_length=64)
    target: str = Field(min_length=1, max_length=200)
    status: OperationStatus = OperationStatus.QUEUED
    progress: float | None = Field(default=None, ge=0.0, le=1.0)
    completed: int | None = Field(default=None, ge=0)
    total: int | None = Field(default=None, ge=0)
    message: str = Field(default="Queued", max_length=2_000)
    error: str | None = Field(default=None, max_length=2_000)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @field_validator("error", "message")
    @classmethod
    def redact_diagnostic_text(cls, value: str | None) -> str | None:
        return str(redact_sensitive(value))[:2_000] if value is not None else None


__all__ = [
    "TERMINAL_OPERATION_STATUSES",
    "OperationKind",
    "OperationRecord",
    "OperationStatus",
]
