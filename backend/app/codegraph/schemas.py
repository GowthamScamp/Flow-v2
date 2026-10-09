"""Response models for the code graph REST API.

Declared rather than returned as free-form dicts so the OpenAPI document, the
generated TypeScript client and ``contract.assertions.ts`` all see the shape the
renderer depends on.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class GraphNodeRef(BaseModel):
    """A node as the services report it; optional fields depend on the query."""

    id: str
    kind: str | None = None
    label: str | None = None
    qualname: str | None = None
    path: str | None = None
    line: int | None = None
    score: float | None = None
    signature: str | None = None
    doc: str | None = None
    #: The relationship that led here (``calls``, ``imports``...).
    edge: str | None = None
    #: Hops from the node an impact was asked about.
    distance: int | None = None
    degree: int | None = None
    rank: float | None = None


class GraphHopVia(BaseModel):
    kind: str | None = None
    direction: Literal["forward", "backward"]


class GraphHop(GraphNodeRef):
    via: GraphHopVia | None = None


class CodeGraphProgress(BaseModel):
    phase: str | None = None
    done: int = 0
    total: int = 0


class CodeGraphStatus(BaseModel):
    state: Literal["idle", "building", "ready", "error"]
    progress: CodeGraphProgress = Field(default_factory=CodeGraphProgress)
    error: str | None = None
    files: int | None = None
    symbols: int | None = None
    packages: int | None = None
    edges: int | None = None
    loc: int | None = None
    version: int | None = None
    #: Seconds since the epoch.
    built_at: float | None = None


class CodeGraphSearchResponse(BaseModel):
    results: list[GraphNodeRef]


class CodeGraphDetails(GraphNodeRef):
    attributes: dict[str, Any] = Field(default_factory=dict)
    callers: list[GraphNodeRef] = Field(default_factory=list)
    callees: list[GraphNodeRef] = Field(default_factory=list)
    imports: list[GraphNodeRef] = Field(default_factory=list)
    imported_by: list[GraphNodeRef] = Field(default_factory=list)
    extends: list[GraphNodeRef] = Field(default_factory=list)
    subclasses: list[GraphNodeRef] = Field(default_factory=list)
    tested_by: list[GraphNodeRef] = Field(default_factory=list)
    contains: list[GraphNodeRef] = Field(default_factory=list)


class CodeGraphViewNode(BaseModel):
    id: str
    label: str | None = None
    kind: str | None = None
    path: str | None = None
    line: int | None = None
    language: str | None = None
    directory: str | None = None
    community: int | None = None
    degree: int = 0
    rank: float = 0.0
    loc: int = 0
    test: bool = False
    #: Clusters only: how many files the community holds.
    size: int | None = None


class CodeGraphViewEdge(BaseModel):
    source: str
    target: str
    kind: str | None = None
    weight: float = 1.0


class CodeGraphView(BaseModel):
    level: Literal["clusters", "files", "symbols"]
    nodes: list[CodeGraphViewNode]
    edges: list[CodeGraphViewEdge]
    #: True when the node cap cut the view short.
    truncated: bool


class CodeGraphPath(BaseModel):
    hops: list[GraphHop]


class CodeGraphImpact(BaseModel):
    count: int
    files: list[str]
    file_count: int
    tests: list[str]
    nodes: list[GraphNodeRef]


class CodeGraphCommunity(BaseModel):
    id: str
    name: str
    size: int
    sample: list[str] = Field(default_factory=list)


class CodeGraphInsights(BaseModel):
    entry_points: list[str]
    hubs: list[GraphNodeRef]
    cycles: list[list[str]]
    orphans: list[GraphNodeRef]
    communities: list[CodeGraphCommunity]


class CodeGraphOverview(BaseModel):
    languages: dict[str, int]
    external_packages: list[str]
    areas: list[CodeGraphCommunity]
    entry_points: list[str]
    hubs: list[str | None]
    cycles: int


class CodeGraphModule(BaseModel):
    path: str
    language: str | None = None
    loc: int | None = None
    churn: int | None = None
    symbols: list[GraphNodeRef]
    imports: list[str]
    imported_by: list[str | None]
    tested_by: list[str | None]
