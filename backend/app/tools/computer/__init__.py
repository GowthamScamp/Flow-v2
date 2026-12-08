"""Work's computer-use tools over Cua Driver (3.0, PLAN §3).

``computer_tools()`` is the group: ``computer_apps``, ``computer_look`` and
``computer_act``. Importing this package loads neither app.computer nor the
Windows-calling parts of access/; they load when a tool first runs.
"""

from __future__ import annotations

from .tools import (
    ComputerActTool,
    ComputerAppsTool,
    ComputerLookTool,
    computer_tools,
)

__all__ = [
    "ComputerActTool",
    "ComputerAppsTool",
    "ComputerLookTool",
    "computer_tools",
]
