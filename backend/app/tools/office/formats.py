"""Which files the Office tools handle, and the libraries each one needs.

Word files use python-docx, which ships with Flow. Excel needs openpyxl and
PowerPoint python-pptx, which are not installed yet (they wait on the owner's
approval): each is imported on first use, by name, so Flow starts and runs
without them, and a call that needs one says plainly that it is missing.
PDFs are read with pypdf, in research's bounded worker process.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from types import ModuleType
from typing import Literal

OfficeKind = Literal["docx", "xlsx", "pptx", "pdf"]

_READABLE: dict[str, OfficeKind] = {
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".xlsm": "xlsx",
    ".pptx": "pptx",
    ".pdf": "pdf",
}
_WRITABLE: dict[str, OfficeKind] = {".docx": "docx", ".xlsx": "xlsx", ".pptx": "pptx"}
_OLD_FORMATS = {
    ".doc": "Word 97-2003 (.doc)",
    ".xls": "Excel 97-2003 (.xls)",
    ".ppt": "PowerPoint 97-2003 (.ppt)",
}

LABELS: dict[OfficeKind, str] = {
    "docx": "Word document",
    "xlsx": "Excel workbook",
    "pptx": "PowerPoint presentation",
    "pdf": "PDF",
}

#: The module each kind imports, and what to say when it is not installed.
_PACKAGES: dict[OfficeKind, tuple[str, str]] = {
    "xlsx": (
        "openpyxl",
        "Excel files need the openpyxl package, which is not installed yet.",
    ),
    "pptx": (
        "pptx",
        "PowerPoint files need the python-pptx package, which is not installed yet.",
    ),
}


class MissingPackage(Exception):
    """The library a file needs is not installed; the message says which."""


class UnsupportedFile(Exception):
    """Not a file the Office tools handle; the message says what they do."""


def read_kind(path: Path) -> OfficeKind:
    """The kind of file ``path`` is, for reading."""

    suffix = path.suffix.lower()
    kind = _READABLE.get(suffix)
    if kind is not None:
        return kind
    raise UnsupportedFile(
        _unsupported(path, "office_read reads .docx, .xlsx, .pptx and .pdf files")
    )


def write_kind(path: Path) -> OfficeKind:
    """The kind of file ``path`` names, for writing."""

    suffix = path.suffix.lower()
    kind = _WRITABLE.get(suffix)
    if kind is not None:
        return kind
    raise UnsupportedFile(
        _unsupported(path, "office_write makes .docx, .xlsx and .pptx files")
    )


def _unsupported(path: Path, what: str) -> str:
    old = _OLD_FORMATS.get(path.suffix.lower())
    if old is not None:
        return (
            f"{path.name} is in the older {old} format, which Flow cannot open. "
            f"{what}; the user can save it in the newer format from Office."
        )
    return f"{path.name} is not an Office file: {what}."


def office_module(kind: OfficeKind) -> ModuleType:
    """The library for ``kind``, imported on first use.

    Raises MissingPackage, with the message to show, when it is not installed.
    """

    module, message = _PACKAGES[kind]
    try:
        return importlib.import_module(module)
    except ImportError as exc:
        raise MissingPackage(message) from exc


def missing_package(kind: OfficeKind) -> str | None:
    """What to say when ``kind`` needs a library that is not installed."""

    if kind not in _PACKAGES:
        return None
    try:
        office_module(kind)
    except MissingPackage as exc:
        return str(exc)
    return None


__all__ = [
    "LABELS",
    "MissingPackage",
    "OfficeKind",
    "UnsupportedFile",
    "missing_package",
    "office_module",
    "read_kind",
    "write_kind",
]
