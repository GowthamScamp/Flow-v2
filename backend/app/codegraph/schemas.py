"""Response models for the code graph REST API.

Declared rather than returned as free-form dicts so the OpenAPI document, the
generated TypeScript client and ``contract.assertions.ts`` all see the shape the
renderer depends on.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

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
    #: An import relationship: the names it brings in.
    names: list[str] | None = None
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


class CodeGraphOutlineItem(BaseModel):
    """One symbol of a file's outline, with the symbols it contains."""

    id: str
    label: str | None = None
    kind: str | None = None
    line: int | None = None
    end_line: int | None = None
    signature: str | None = None
    children: list[CodeGraphOutlineItem] = Field(default_factory=list)


class CodeGraphMetrics(BaseModel):
    loc: int = 0
    #: Commits that touched the file in the last 1,000 (0 without git).
    churn: int = 0
    #: Code relationships into and out of the node.
    fan_in: int = 0
    fan_out: int = 0


class CodeGraphDetails(GraphNodeRef):
    attributes: dict[str, Any] = Field(default_factory=dict)
    callers: list[GraphNodeRef] = Field(default_factory=list)
    callees: list[GraphNodeRef] = Field(default_factory=list)
    imports: list[GraphNodeRef] = Field(default_factory=list)
    #: Files that import this file, or (for a symbol) import it by name.
    imported_by: list[GraphNodeRef] = Field(default_factory=list)
    extends: list[GraphNodeRef] = Field(default_factory=list)
    subclasses: list[GraphNodeRef] = Field(default_factory=list)
    tested_by: list[GraphNodeRef] = Field(default_factory=list)
    contains: list[GraphNodeRef] = Field(default_factory=list)
    outline: list[CodeGraphOutlineItem] = Field(default_factory=list)
    metrics: CodeGraphMetrics | None = None


class CodeGraphImportLink(BaseModel):
    """One file importing another (or a package), with what it brings in."""

    source: str
    target: str
    kind: str
    names: list[str] = Field(default_factory=list)
    lines: list[int] = Field(default_factory=list)


class CodeGraphEdgePair(BaseModel):
    """One call or inheritance between two pieces of code."""

    source: GraphNodeRef
    target: GraphNodeRef
    kind: str
    lines: list[int] = Field(default_factory=list)


class CodeGraphOccurrence(BaseModel):
    path: str
    line: int
    kind: str
    #: The source line, when it could be read.
    text: str | None = None


class CodeGraphFilePair(BaseModel):
    source: str
    target: str
    weight: int


class CodeGraphEdgeDetails(BaseModel):
    """Why one drawn node connects to another."""

    source: GraphNodeRef
    target: GraphNodeRef
    kinds: list[str]
    names: list[str]
    imports: list[CodeGraphImportLink]
    pairs: list[CodeGraphEdgePair]
    occurrences: list[CodeGraphOccurrence]
    #: Folders and areas: the file pairs that make up the connection.
    files: list[CodeGraphFilePair]
    #: Relationships found, before the lists were cut short.
    total: int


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
    #: Commits touching the node's file(s) in the last 1,000.
    churn: int = 0
    test: bool = False
    #: Clusters and folders: how many files the node holds.
    size: int | None = None
    #: Folders: drawn for context, outside the folder that was opened.
    context: bool = False


class CodeGraphViewEdge(BaseModel):
    source: str
    target: str
    kind: str | None = None
    weight: float = 1.0


class CodeGraphView(BaseModel):
    level: Literal["clusters", "folders", "files", "symbols"]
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
    #: An impact of several files: those of them in the graph.
    changed: list[str] = Field(default_factory=list)


class CodeGraphImpactRequest(BaseModel):
    """The files whose dependents are wanted (a conversation's changes)."""

    paths: list[Annotated[str, Field(min_length=1, max_length=2_000)]] = Field(
        max_length=500
    )


class CodeGraphHotspot(BaseModel):
    path: str
    churn: int
    loc: int
    score: float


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
    #: Files that change most and are largest (empty without git history).
    hotspots: list[CodeGraphHotspot] = Field(default_factory=list)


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
