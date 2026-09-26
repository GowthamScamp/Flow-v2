"""Convenience: instantiate the chat-mode tool set."""

from __future__ import annotations

from ..base import Tool
from .recall_memory import RecallMemoryTool
from .search_documents import SearchDocumentsTool


def chat_tools() -> list[Tool]:
    """The two retrieval tools, in a stable order.

    Documents first: when a user has added something on the topic, that is the
    better answer than recalling a half-remembered exchange about it.
    """

    return [SearchDocumentsTool(), RecallMemoryTool()]
