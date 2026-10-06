"""Strict REST request and response schemas used by the local workbench."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..rag.limits import MAX_DOCUMENT_BASE64_CHARS
from ..settings import (
    ConversationSettings,
    SearchProfilePublic,
    WorkspacePermissionMode,
)
from ..settings.models import ToolPermissionMap


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ClientErrorReport(StrictRequest):
    kind: Literal["error", "unhandledrejection", "component", "chunk"]
    name: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    surface: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9 _.-]+$")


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
    project_id: str | None = Field(default=None, max_length=64)
    settings: ConversationSettings | None = None
    provider_id: str | None = Field(default=None, max_length=64)
    workspace_id: str | None = Field(default=None, max_length=64)
    permission_mode: WorkspacePermissionMode | None = None
    tool_permissions: ToolPermissionMap = Field(default_factory=dict, max_length=64)


class SessionPatch(StrictRequest):
    title: str | None = Field(default=None, max_length=200)
    provider_id: str | None = Field(default=None, max_length=64)
    workspace_id: str | None = Field(default=None, max_length=64)
    permission_mode: WorkspacePermissionMode | None = None
    tool_permissions: ToolPermissionMap | None = Field(default=None, max_length=64)
    pinned: bool | None = None
    #: Move into a project, or out of one with null.
    project_id: str | None = Field(default=None, max_length=64)
    settings: ConversationSettings | None = None


class ProjectCreate(StrictRequest):
    name: str = Field(min_length=1, max_length=120)
    instructions: str = Field(default="", max_length=16_000)


class ProjectPatch(StrictRequest):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    instructions: str | None = Field(default=None, max_length=16_000)


class AttachmentCreate(StrictRequest):
    """A file for the next prompt, base64 in JSON like library documents."""

    filename: str = Field(min_length=1, max_length=255)
    media_type: str = Field(min_length=1, max_length=120)
    #: 32 MiB of bytes is the largest file accepted (a PDF), as base64.
    content_base64: str = Field(min_length=1, max_length=44_739_244)
    session_id: str | None = Field(default=None, max_length=64)
    project_id: str | None = Field(default=None, max_length=64)


class CanvasCreate(StrictRequest):
    title: str = Field(default="", max_length=200)
    content: str = Field(max_length=2 * 1024 * 1024)
    language: str = Field(
        default="markdown", max_length=40, pattern=r"^[A-Za-z0-9_+#.-]*$"
    )


class CanvasUpdate(StrictRequest):
    content: str = Field(max_length=2 * 1024 * 1024)
    title: str | None = Field(default=None, max_length=200)


class SessionImport(StrictRequest):
    #: A conversation exported as JSON by this app (format "open-friday/1").
    document: dict[str, Any]


class ReportExport(StrictRequest):
    format: Literal["markdown", "html", "pdf"] = "markdown"


class OllamaPullRequest(StrictRequest):
    model: str = Field(
        min_length=1,
        max_length=200,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._/+:-]{0,199}$",
    )


class DocumentCreate(StrictRequest):
    """A file to add to the chat document library.

    Content arrives base64-encoded in a JSON body rather than as multipart form
    data: multipart would require `python-multipart`, and adding a runtime
    dependency -- with its lockfile entry, audit surface and PyInstaller
    hiddenimports -- to accept a file upload is a poor trade when base64 in the
    schema the rest of this API already uses does the same job.
    """

    filename: str = Field(min_length=1, max_length=200)
    content_base64: str = Field(min_length=1, max_length=MAX_DOCUMENT_BASE64_CHARS)
    media_type: str | None = Field(default=None, max_length=200)

    @field_validator("filename")
    @classmethod
    def normalize_filename(cls, value: str) -> str:
        # A library title is displayed, never used as a path -- but a name
        # carrying separators or control characters would still be misleading.
        cleaned = value.replace("\\", "/").split("/")[-1].strip()
        cleaned = "".join(
            character
            for character in cleaned
            if character >= " " and character != "\x7f"
        )
        if not cleaned:
            raise ValueError("filename must not be empty")
        return cleaned[:200]


class DocumentReindex(StrictRequest):
    """Fresh content for a document already in the library.

    The uploaded bytes are deliberately not retained -- only the extracted text
    and its chunks are -- so re-indexing has to be given the file again. That
    keeps the library from doubling as a second copy of the user's disk.
    """

    content_base64: str = Field(min_length=1, max_length=MAX_DOCUMENT_BASE64_CHARS)
    media_type: str | None = Field(default=None, max_length=200)


class GraphQueryRequest(StrictRequest):
    # Kept a Literal, and kept in step with ``GRAPH_QUERY_ACTIONS`` by
    # ``test_graph_action_contract.py``: a patterned `str` would be erased to a
    # bare `string` in the OpenAPI schema, so the generated TypeScript client
    # could not express the constraint the backend enforces.
    action: Literal["query", "path", "explain", "affected", "god-nodes"]
    query: str | None = Field(default=None, min_length=1, max_length=500)
    source: str | None = Field(default=None, min_length=1, max_length=500)
    target: str | None = Field(default=None, min_length=1, max_length=500)
    depth: int | None = Field(default=None, ge=1, le=5)
    top: int | None = Field(default=None, ge=1, le=50)


class GraphMapNode(BaseModel):
    """One drawable node: a group super-node, or a real symbol when focused."""

    id: str
    label: str
    kind: str
    file: str | None = None
    line: int | None = None
    #: An opaque, unique group key (``community:7`` or a directory path). Pass
    #: it back as ``group`` to drill in; show ``label``, never this.
    group: str | None = None
    degree: int = 0
    #: How many real nodes a group stands for; always 1 for a real node.
    size: int = 1


class GraphMapEdge(BaseModel):
    source: str
    target: str
    relation: str
    weight: float = 1.0


class GraphMapResponse(BaseModel):
    """A bounded projection of the code graph.

    Declared as a real model rather than a free-form dict because the renderer
    consumes this structurally: an untyped response is erased to `unknown` in
    the generated client, which is exactly the drift the contract assertions
    exist to catch everywhere else.
    """

    mode: Literal["overview", "group", "focus"]
    nodes: list[GraphMapNode]
    edges: list[GraphMapEdge]
    total_nodes: int
    total_edges: int
    #: True when a cap cut the result short, so the UI can say it is partial.
    truncated: bool
    focus: str | None = None
    grouped_by: Literal["community", "directory"] | None = None


class GraphSymbol(BaseModel):
    id: str
    label: str
    kind: str
    file: str | None = None
    line: int | None = None
    degree: int = 0


class GraphSymbolsResponse(BaseModel):
    symbols: list[GraphSymbol]


class GraphOverviewResponse(BaseModel):
    """graphify's own prose, or nulls when the build wrote none."""

    report: str | None = None
    wiki: str | None = None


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
    "AttachmentCreate",
    "CanvasCreate",
    "CanvasUpdate",
    "DocumentCreate",
    "DocumentReindex",
    "FileWrite",
    "GraphMapEdge",
    "GraphMapNode",
    "GraphMapResponse",
    "GraphOverviewResponse",
    "GraphQueryRequest",
    "GraphSymbol",
    "GraphSymbolsResponse",
    "OllamaPullRequest",
    "ProjectCreate",
    "ProjectPatch",
    "ReportExport",
    "SearchProfileTestResult",
    "SessionCreate",
    "SessionImport",
    "SessionPatch",
    "StrictRequest",
    "WorkspaceEntryCreate",
    "WorkspaceEntryRename",
]
