"""Office and PDF files as the Markdown lines office_read pages through.

- **Word** (python-docx): paragraphs and tables in reading order; headings,
  lists and quotes by their style, bold and italic by their runs, links as
  Markdown links. It is the same line format office_write takes.
- **PDF** (pypdf): the text of each page, read in research's bounded worker
  process (tools/research/fetch_page.py), since a PDF is a program of sorts.
- **Excel** and **PowerPoint**: through openpyxl and python-pptx, imported on
  first use (formats.py): without them the call says the library is missing.

Each reader takes the file's bytes, already bounded (files.py).
"""

from __future__ import annotations

import asyncio
import io
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from .files import MAX_FILE_BYTES, OfficeFileError, check_package
from .formats import MissingPackage, OfficeKind, office_module
from .markdown import one_line, table_row, table_rule

if TYPE_CHECKING:
    from docx.table import Table
    from docx.text.hyperlink import Hyperlink
    from docx.text.paragraph import Paragraph
    from docx.text.run import Run

#: The most rows one sheet gives; the rest are left out and say so.
MAX_SHEET_ROWS = 5_000


async def read_lines(kind: OfficeKind, data: bytes) -> tuple[list[str], str]:
    """The file as lines, and a few words about it (``3 pages``)."""

    if kind == "pdf":
        return await _pdf_lines(data)
    check_package(data)
    reader = {"docx": docx_lines, "xlsx": xlsx_lines, "pptx": pptx_lines}[kind]
    try:
        return await asyncio.to_thread(reader, data)
    except (OfficeFileError, MissingPackage):
        raise
    except Exception as exc:
        # A part of the file the library stumbles on after opening it.
        raise OfficeFileError(f"part of it could not be read ({exc})") from exc


# -- Word ----------------------------------------------------------------------


def docx_lines(data: bytes) -> tuple[list[str], str]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise OfficeFileError(
            f"it could not be read as a Word document ({exc})"
        ) from exc
    lines: list[str] = []
    tables = 0
    for block in _blocks(document.element.body, document):
        if isinstance(block, Paragraph):
            line = paragraph_line(block)
            if line or (lines and lines[-1]):
                lines.append(line)
        elif isinstance(block, Table):
            tables += 1
            if lines and lines[-1]:
                lines.append("")
            lines += table_lines(block)
            lines.append("")
    while lines and not lines[-1]:
        lines.pop()
    about = f"{len(lines)} lines" + (f", {tables} table(s)" if tables else "")
    return lines, about


def _tag(element: Any) -> str:
    return str(element.tag).rpartition("}")[2]


def _blocks(parent: Any, document: Any) -> Iterator[Paragraph | Table]:
    """The document's paragraphs and tables in order, those in content controls
    too. python-docx passes over those, so a form's filled-in fields, a cover
    page or a table of contents was missing with nothing said."""

    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in parent.iterchildren():
        tag = _tag(child)
        if tag == "p":
            yield Paragraph(child, document)
        elif tag == "tbl":
            yield Table(child, document)
        elif tag in ("sdt", "sdtContent"):
            yield from _blocks(child, document)


#: What may stand between a paragraph and its text: a content control, or text
#: added while changes were being tracked. What was deleted then is left out.
_INSIDE_PARAGRAPH = frozenset(
    {"sdt", "sdtContent", "ins", "moveTo", "smartTag", "customXml"}
)


def _inline(parent: Any, paragraph: Paragraph) -> Iterator[Run | Hyperlink]:
    from docx.text.hyperlink import Hyperlink
    from docx.text.run import Run

    for child in parent.iterchildren():
        tag = _tag(child)
        if tag == "r":
            yield Run(child, paragraph)
        elif tag == "hyperlink":
            yield Hyperlink(child, paragraph)
        elif tag in _INSIDE_PARAGRAPH:
            yield from _inline(child, paragraph)


def _runs_markdown(paragraph: Paragraph) -> str:
    """The paragraph's text with **bold**, *italic* and [links](url)."""

    from docx.text.hyperlink import Hyperlink
    from docx.text.run import Run

    pieces: list[tuple[str, bool, bool]] = []
    for item in _inline(paragraph._p, paragraph):
        if isinstance(item, Run):
            pieces.append((item.text, bool(item.bold), bool(item.italic)))
        elif isinstance(item, Hyperlink):
            text = item.text
            address = item.address or ""
            if address and text:
                pieces.append((f"[{text}]({address})", False, False))
            else:
                pieces.append((text, False, False))
    merged: list[tuple[str, bool, bool]] = []
    for text, bold, italic in pieces:
        if merged and merged[-1][1:] == (bold, italic):
            merged[-1] = (merged[-1][0] + text, bold, italic)
        else:
            merged.append((text, bold, italic))
    out: list[str] = []
    for text, bold, italic in merged:
        core = text.strip()
        if not core or not (bold or italic):
            out.append(text)
            continue
        mark = "***" if bold and italic else ("**" if bold else "*")
        lead = text[: len(text) - len(text.lstrip())]
        trail = text[len(text.rstrip()) :]
        out.append(f"{lead}{mark}{core}{mark}{trail}")
    return one_line("".join(out))


def _depth(style: str) -> int:
    digits = "".join(ch for ch in style if ch.isdigit())
    return max(0, int(digits) - 1) if digits else 0


def paragraph_line(paragraph: Paragraph) -> str:
    """One paragraph as one line of Markdown ("" for an empty one)."""

    text = _runs_markdown(paragraph)
    if not text:
        return ""
    style = (paragraph.style.name if paragraph.style is not None else "") or ""
    lowered = style.lower()
    if lowered == "title":
        return f"# {text}"
    if lowered.startswith("heading"):
        level = min(max(_depth(style) + 1, 1), 6)
        return "#" * level + " " + text
    if lowered.startswith("list bullet"):
        return "  " * _depth(style) + "- " + text
    if lowered.startswith("list number"):
        return "  " * _depth(style) + "1. " + text
    if "quote" in lowered:
        return f"> {text}"
    return text


def table_lines(table: Table) -> list[str]:
    rows = [[one_line(cell.text) for cell in row.cells] for row in table.rows]
    rows = [row for row in rows if any(row)]
    if not rows:
        return []
    width = max(len(row) for row in rows)
    padded = [row + [""] * (width - len(row)) for row in rows]
    return [
        table_row(padded[0]),
        table_rule(width),
        *(table_row(r) for r in padded[1:]),
    ]


# -- PDF -----------------------------------------------------------------------


def _pdf_limits() -> Any:
    from ..research.fetch_page import PdfLimits

    return PdfLimits(
        max_input_bytes=MAX_FILE_BYTES,
        max_pages=2_000,
        max_chars=2_000_000,
        timeout_s=120.0,
        memory_bytes=1024 * 1024 * 1024,
        result_bytes=2_000_000 * 4 + 64 * 1024,
        queue_timeout_s=120.0,
        refuse_truncation=False,
    )


async def _pdf_lines(data: bytes) -> tuple[list[str], str]:
    from ..research.fetch_page import pdf_extract_isolated

    try:
        text, _title, pages = await pdf_extract_isolated(data, limits=_pdf_limits())
    except Exception as exc:
        raise OfficeFileError(f"the PDF could not be read ({exc})") from exc
    lines: list[str] = []
    for raw in text.splitlines():
        line = raw.rstrip()
        if line or (lines and lines[-1]):
            lines.append(line)
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        raise OfficeFileError(
            "it has no text to read: it may be scanned pages, which Flow cannot "
            "read as text"
        )
    return lines, f"{pages} page(s)" if pages is not None else "a PDF"


# -- Excel and PowerPoint (libraries imported on first use) --------------------


def xlsx_lines(data: bytes) -> tuple[list[str], str]:
    openpyxl = office_module("xlsx")
    try:
        workbook = openpyxl.load_workbook(
            io.BytesIO(data), read_only=True, data_only=True
        )
        written = openpyxl.load_workbook(io.BytesIO(data), read_only=True)
    except Exception as exc:
        raise OfficeFileError(f"it could not be read as a workbook ({exc})") from exc
    lines: list[str] = []
    sheets = formulas = 0
    try:
        for sheet, source in zip(workbook.worksheets, written.worksheets, strict=True):
            sheets += 1
            lines += [f"## {one_line(str(sheet.title))}", ""]
            rows: list[list[str]] = []
            cut = False
            # The size a file gives for its sheets can be wrong: too small hides
            # cells, and too large walks a million empty rows.
            sheet.reset_dimensions()
            source.reset_dimensions()
            for values, typed in zip(
                sheet.iter_rows(values_only=True),
                source.iter_rows(values_only=True),
                strict=False,
            ):
                cells: list[str] = []
                for index, value in enumerate(values):
                    formula = typed[index] if index < len(typed) else None
                    if isinstance(formula, str) and formula.startswith("="):
                        formulas += 1
                        # Excel has not worked it out yet: the formula says more
                        # than an empty cell.
                        value = formula if value is None else value
                    cells.append("" if value is None else one_line(str(value)))
                while cells and not cells[-1]:
                    cells.pop()
                if not cells:
                    continue
                if len(rows) >= MAX_SHEET_ROWS:
                    cut = True
                    break
                rows.append(cells)
            if rows:
                width = max(len(row) for row in rows)
                padded = [row + [""] * (width - len(row)) for row in rows]
                lines += [table_row(padded[0]), table_rule(width)]
                lines += [table_row(row) for row in padded[1:]]
            else:
                lines.append("(empty sheet)")
            if cut:
                lines.append(f"(Only the first {MAX_SHEET_ROWS:,} rows are shown.)")
            lines.append("")
    finally:
        workbook.close()
        written.close()
    while lines and not lines[-1]:
        lines.pop()
    about = f"{sheets} sheet(s)"
    if formulas:
        about += f", {formulas} formula(s), shown as their last results"
    return lines, about


def _shapes(shapes: Any) -> Iterator[Any]:
    """Every shape on a slide, those inside groups too."""

    for shape in shapes:
        inner = getattr(shape, "shapes", None)
        if inner is None:
            yield shape
        else:
            yield from _shapes(inner)


def pptx_lines(data: bytes) -> tuple[list[str], str]:
    pptx = office_module("pptx")
    try:
        presentation = pptx.Presentation(io.BytesIO(data))
    except Exception as exc:
        raise OfficeFileError(
            f"it could not be read as a presentation ({exc})"
        ) from exc
    lines: list[str] = []
    count = 0
    for count, slide in enumerate(presentation.slides, start=1):
        title_shape = slide.shapes.title
        title = one_line(title_shape.text) if title_shape is not None else ""
        lines.append(f"# {title or f'Slide {count}'}")
        for shape in _shapes(slide.shapes):
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for paragraph in shape.text_frame.paragraphs:
                    # Its own text, not its runs': those leave out the breaks,
                    # and two lines of a box ran together as one word.
                    text = one_line(paragraph.text)
                    if text:
                        lines.append("  " * int(paragraph.level or 0) + "- " + text)
            if getattr(shape, "has_table", False) and shape.has_table:
                rows = [
                    [one_line(cell.text) for cell in row.cells]
                    for row in shape.table.rows
                ]
                if rows:
                    width = max(len(row) for row in rows)
                    lines += [table_row(rows[0]), table_rule(width)]
                    lines += [table_row(row) for row in rows[1:]]
        lines.append("")
    while lines and not lines[-1]:
        lines.pop()
    return lines, f"{count} slide(s)"


__all__ = [
    "MAX_SHEET_ROWS",
    "docx_lines",
    "paragraph_line",
    "pptx_lines",
    "read_lines",
    "table_lines",
    "xlsx_lines",
]
