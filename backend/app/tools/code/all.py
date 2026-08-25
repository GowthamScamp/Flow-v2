"""Convenience: instantiate the full coding-mode tool set."""

from __future__ import annotations

from ..base import Tool
from .code_graph import CodeGraphTool
from .edit_file import EditFileTool
from .list_dir import ListDirTool
from .read_file import ReadFileTool
from .run_command import RunCommandTool
from .run_tests import RunTestsTool
from .search_code import SearchCodeTool
from .write_file import WriteFileTool


def coding_tools(*, include_graph: bool = False) -> list[Tool]:
    """The seven coding tools, in a stable order.

    ``include_graph`` appends the ``code_graph`` tool; the caller opts in only
    when a workspace knowledge graph exists (or is building) so the model never
    sees a tool that cannot possibly succeed.
    """
    tools: list[Tool] = [
        ReadFileTool(),
        ListDirTool(),
        WriteFileTool(),
        EditFileTool(),
        SearchCodeTool(),
        RunCommandTool(),
        RunTestsTool(),
    ]
    if include_graph:
        tools.append(CodeGraphTool())
    return tools
