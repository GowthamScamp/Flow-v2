"""Convenience: instantiate the full research-mode tool set."""

from __future__ import annotations

from ..base import Tool
from .fetch_page import FetchPageTool
from .save_note import SaveNoteTool
from .synthesize import SynthesizeTool
from .web_search import WebSearchTool


def research_tools() -> list[Tool]:
    """The four research tools, in a stable order."""
    return [
        WebSearchTool(),
        FetchPageTool(),
        SaveNoteTool(),
        SynthesizeTool(),
    ]
