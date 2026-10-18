"""Convenience: instantiate the research-mode tool sets."""

from __future__ import annotations

from ..base import Tool, ToolContext
from ..registry import ToolRegistry
from .fetch_page import FetchPageTool
from .read_source import ReadSourceTool
from .save_note import SaveNoteTool
from .scholarly import SearchPapersTool, SearchWikipediaTool
from .synthesize import SynthesizeTool
from .web_search import WebSearchTool


def research_tools() -> list[Tool]:
    """The single-loop research tools, in a stable order."""
    return [
        WebSearchTool(),
        FetchPageTool(),
        ReadSourceTool(),
        SaveNoteTool(),
        SynthesizeTool(),
    ]


def worker_registry(ctx: ToolContext) -> ToolRegistry:
    """A research worker's tools: search, read and record -- nothing else.

    Workers read untrusted pages, so they get no tool that writes, runs a
    command or sends data anywhere but the search services (spec 7.8).
    """

    registry = ToolRegistry(ctx)
    if ctx.search_provider is not None:
        registry.register(WebSearchTool())
    for tool in (
        SearchPapersTool(),
        SearchWikipediaTool(),
        FetchPageTool(),
        ReadSourceTool(),
        SaveNoteTool(),
    ):
        registry.register(tool)
    return registry


#: The only tools a research worker may ever hold.
WORKER_TOOL_NAMES = frozenset(
    {
        "web_search",
        "search_papers",
        "search_wikipedia",
        "fetch_page",
        "read_source",
        "save_note",
    }
)
