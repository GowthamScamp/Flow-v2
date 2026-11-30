"""Office: Word, Excel, PowerPoint and PDF files in the folders the user shared.

``office_tools()`` is Work's group: ``office_read``, ``office_write`` and
``office_edit``. python-docx, pypdf, openpyxl and python-pptx are imported
when a tool first needs them, never at startup.
"""

from __future__ import annotations

from .tools import OfficeEditTool, OfficeReadTool, OfficeWriteTool, office_tools

__all__ = ["OfficeEditTool", "OfficeReadTool", "OfficeWriteTool", "office_tools"]
