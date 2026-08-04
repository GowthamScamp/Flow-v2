"""Convenience: instantiate the full coding-mode tool set."""

from __future__ import annotations

from ..base import Tool
from .edit_file import EditFileTool
from .list_dir import ListDirTool
from .read_file import ReadFileTool
from .run_command import RunCommandTool
from .run_tests import RunTestsTool
from .search_code import SearchCodeTool
from .write_file import WriteFileTool


def coding_tools() -> list[Tool]:
    """The seven coding tools, in a stable order."""
    return [
        ReadFileTool(),
        ListDirTool(),
        WriteFileTool(),
        EditFileTool(),
        SearchCodeTool(),
        RunCommandTool(),
        RunTestsTool(),
    ]
