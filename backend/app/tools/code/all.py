"""Convenience: instantiate the full coding-mode tool set."""

from __future__ import annotations

from ..base import Tool
from .command_status import CommandStatusTool
from .edit_file import EditFileTool, MultiEditFileTool
from .git_tool import GitTool
from .glob_files import GlobTool
from .graph_query import GraphQueryTool
from .list_dir import ListDirTool
from .read_file import ReadFileTool
from .run_command import RunCommandTool
from .run_tests import RunTestsTool
from .search_code import SearchCodeTool
from .write_file import WriteFileTool


def coding_tools(
    *, include_graph: bool = False, multi_edit: bool = False
) -> list[Tool]:
    """The coding tools, in a stable order.

    ``include_graph`` appends the ``graph_query`` tool; the caller opts in only
    when the workspace code graph is enabled (built or building) so the model
    never sees a tool that cannot possibly succeed. ``multi_edit`` offers
    edit_file's ``edits[]`` (HarnessFlags.multi_edit).
    """
    tools: list[Tool] = [
        ReadFileTool(),
        ListDirTool(),
        GlobTool(),
        SearchCodeTool(),
        WriteFileTool(),
        MultiEditFileTool() if multi_edit else EditFileTool(),
        GitTool(),
        RunCommandTool(),
        RunTestsTool(),
        CommandStatusTool(),
    ]
    if include_graph:
        tools.append(GraphQueryTool())
    return tools
