"""The web group both modes share: read-only search and page reading (4.10).

The note-taking and report tools stay in Research. Each call is under the same
``external_apis`` approval Research uses.
"""

from __future__ import annotations

from collections.abc import Sequence

from ...search.base import SearchFilters
from ...tools.base import Tool
from ...tools.research.all import research_tools
from .base import Setup

WEB_TOOLS = frozenset({"web_search", "fetch_page"})
#: A page that has not answered in this long is not worth the reply's time.
FETCH_TIMEOUT_S = 8.0
#: Chat search trades depth for speed: passages with every result, so a reply
#: rarely needs to fetch the pages themselves.
SEARCH_HINTS = SearchFilters(depth="fast", chunks_per_source=3)


def web_tools(setup: Setup) -> Sequence[Tool]:
    return [tool for tool in research_tools() if tool.name in WEB_TOOLS]


__all__ = ["FETCH_TIMEOUT_S", "SEARCH_HINTS", "WEB_TOOLS", "web_tools"]
