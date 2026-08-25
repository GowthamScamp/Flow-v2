"""Strict REST request and response schemas used by the local workbench."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..settings import SearchProfilePublic, WorkspacePermissionMode


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchProfileTestResult(StrictRequest):
    ok: bool
    search_profile_id: str = Field(min_length=1, max_length=64)
    checked_at: datetime
    message: str = Field(min_length=1, max_length=2_000)
    result_count: int = Field(ge=0)
    profile: SearchProfilePublic


class SessionCreate(StrictRequest):
    mode: Literal["coding", "research", "chat", "skeleton"] = "coding"
    title: str = Field(default="", max_length=200)
    provider_id: str | None = Field(default=None, max_length=64)
    workspace_id: str | None = Field(default=None, max_length=64)
    permission_mode: WorkspacePermissionMode | None = None


class SessionPatch(StrictRequest):
    title: str | None = Field(default=None, max_length=200)
    provider_id: str | None = Field(default=None, max_length=64)
    workspace_id: str | None = Field(default=None, max_length=64)
    permission_mode: WorkspacePermissionMode | None = None


class ReportExport(StrictRequest):
    format: Literal["markdown", "html", "pdf"] = "markdown"


class OllamaPullRequest(StrictRequest):
    model: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}$",
    )


class GraphQueryRequest(StrictRequest):
    action: Literal["query", "path", "explain", "affected"]
    query: str | None = Field(default=None, min_length=1, max_length=500)
    source: str | None = Field(default=None, min_length=1, max_length=500)
    target: str | None = Field(default=None, min_length=1, max_length=500)
    depth: int | None = Field(default=None, ge=1, le=5)


class FileWrite(StrictRequest):
    # File content is byte-significant text: stripping would silently remove
    # indentation and final newlines from editor saves.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)

    path: str = Field(min_length=1, max_length=2_000)
    content: str = Field(max_length=2 * 1024 * 1024)
    expected_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("path must not be empty")
        return normalized


def _workspace_relative_path(value: str) -> str:
    """Reject the shapes the path jail would have to interpret rather than obey.

    ``resolve_in_jail`` is still the authority and runs on every request; this
    only refuses input that is meaningless for an explorer action, so a caller
    gets a clear 422 instead of a jail rejection or a surprising target.
    """
    normalized = value.strip().replace("\\", "/")
    if not normalized:
        raise ValueError("path must not be empty")
    if normalized.startswith("/"):
        raise ValueError("path must be relative to the workspace root")
    segments = normalized.split("/")
    if any(segment in {"", ".", ".."} for segment in segments):
        raise ValueError("path must not contain empty or relative segments")
    # A drive qualifier must be refused here, on every platform. `Path(root) / p`
    # *discards the root* when `p` is drive-absolute, so on Windows a "C:/..."
    # path would be silently reinterpreted as a host path rather than joined —
    # the jail catches it, but only after the meaning has already changed.
    # Rejecting the colon keeps the refusal identical on Linux, where the same
    # string would otherwise be an ordinary relative directory name.
    if any(":" in segment for segment in segments):
        raise ValueError("path must not contain a drive or stream qualifier")
    if any(character < " " or character == "\x7f" for character in normalized):
        raise ValueError("path must not contain control characters")
    return normalized


class WorkspaceEntryCreate(StrictRequest):
    """Create an empty file or a directory inside the workspace."""

    path: str = Field(min_length=1, max_length=2_000)
    kind: Literal["file", "directory"] = "file"

    @field_validator("path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return _workspace_relative_path(value)


class WorkspaceEntryRename(StrictRequest):
    """Move a file or directory to another path inside the same workspace."""

    path: str = Field(min_length=1, max_length=2_000)
    new_path: str = Field(min_length=1, max_length=2_000)

    @field_validator("path", "new_path")
    @classmethod
    def normalize_path(cls, value: str) -> str:
        return _workspace_relative_path(value)


__all__ = [
    "FileWrite",
    "OllamaPullRequest",
    "ReportExport",
    "SearchProfileTestResult",
    "WorkspaceEntryCreate",
    "WorkspaceEntryRename",
    "SessionCreate",
    "SessionPatch",
    "StrictRequest",
]
