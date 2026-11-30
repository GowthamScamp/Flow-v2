"""Making Office files from office_write's lines, and editing Word files.

- **Word** (python-docx): headings, bullet and numbered lists by depth,
  quotes, tables (a rule after the first row makes it a header), and
  **bold**, *italic*, ``code`` and links within a line.
- **Excel** (openpyxl): each ``#`` heading starts a sheet, each table row is
  a row; numbers are stored as numbers. A formula that reaches outside the
  workbook (WEBSERVICE, HYPERLINK, DDE and the like) is refused: a page the
  agent read must not be able to make a file that phones home.
- **PowerPoint** (python-pptx): each ``#`` heading starts a slide titled
  with it; the lines after it are its bullets.

``edit_docx`` replaces text in a Word file's paragraphs (tables included)
and adds lines at its end, keeping the rest of the file as it was.
"""

from __future__ import annotations

import io
import re
from typing import TYPE_CHECKING, Any

from .formats import OfficeKind, office_module
from .markdown import ContentError, Line, parse_lines, plain

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument
    from docx.text.paragraph import Paragraph

#: Formula functions that reach outside the workbook, and DDE's ``cmd|'...'``.
_OUTSIDE = re.compile(
    r"\b(WEBSERVICE|FILTERXML|HYPERLINK|RTD|DDE|DDEAUTO|CALL|REGISTER|EXEC|"
    r"IMPORTXML|IMPORTDATA|IMPORTHTML|IMPORTRANGE|IMAGE)\s*\(|\|",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"[-+]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?")
_SHEET_FORBIDDEN = re.compile(r"[\[\]:*?/\\]")


def build(kind: OfficeKind, content: str) -> bytes:
    """The file ``content`` describes, as bytes. Raises ContentError."""

    lines = parse_lines(content)
    if not any(line.kind != "blank" for line in lines):
        raise ContentError("content is empty: give the file's text as Markdown lines.")
    if kind == "docx":
        return docx_bytes(lines)
    if kind == "xlsx":
        return xlsx_bytes(lines)
    if kind == "pptx":
        return pptx_bytes(lines)
    raise ContentError(f"Flow cannot write {kind} files.")


# -- Word ----------------------------------------------------------------------


def docx_bytes(lines: list[Line]) -> bytes:
    from docx import Document

    document = Document()
    add_lines(document, lines)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _add_runs(paragraph: Paragraph, text: str) -> None:
    from docx.shared import Pt

    from ...reports import parse_inline

    for span in parse_inline(text):
        label = span.text
        if span.link and span.link != span.text:
            label = f"{span.text} ({span.link})"
        run = paragraph.add_run(label)
        run.bold = span.bold or None
        run.italic = span.italic or None
        if span.code:
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        if span.link:
            run.underline = True


def _list_style(base: str, depth: int) -> str:
    return base if depth <= 0 else f"{base} {min(depth + 1, 3)}"


def add_lines(document: DocxDocument, lines: list[Line]) -> None:
    """Add ``lines`` to the end of ``document``."""

    rows: list[tuple[str, ...]] = []
    header = False

    def flush() -> None:
        nonlocal header
        if not rows:
            return
        width = max(len(row) for row in rows)
        table = document.add_table(rows=0, cols=width)
        table.style = "Table Grid"
        for index, row in enumerate(rows):
            cells = table.add_row().cells
            for column, value in enumerate(row):
                paragraph = cells[column].paragraphs[0]
                _add_runs(paragraph, value)
                if index == 0 and header:
                    for run in paragraph.runs:
                        run.bold = True
        rows.clear()
        header = False

    for line in lines:
        if line.kind == "rule":
            header = header or len(rows) == 1
            continue
        if line.kind == "row":
            rows.append(line.cells)
            continue
        flush()
        if line.kind == "heading":
            _add_runs(
                document.add_heading("", level=min(max(line.level, 1), 9)), line.text
            )
        elif line.kind == "bullet":
            paragraph = document.add_paragraph(
                style=_list_style("List Bullet", line.level)
            )
            _add_runs(paragraph, line.text)
        elif line.kind == "number":
            paragraph = document.add_paragraph(
                style=_list_style("List Number", line.level)
            )
            _add_runs(paragraph, line.text)
        elif line.kind == "quote":
            _add_runs(document.add_paragraph(style="Quote"), line.text)
        elif line.kind == "text":
            _add_runs(document.add_paragraph(), line.text)
    flush()


def _paragraphs(document: DocxDocument) -> list[Paragraph]:
    found = list(document.paragraphs)
    # A merged cell appears once per column it spans; its XML element is the
    # same each time (held here, so lxml keeps one proxy for it).
    seen: list[object] = []
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                element = cell._tc
                if any(element is other for other in seen):
                    continue
                seen.append(element)
                found += cell.paragraphs
    return found


def _replace_in(paragraph: Paragraph, find: str, new: str) -> None:
    from docx.text.hyperlink import Hyperlink

    for run in paragraph.runs:
        if find in run.text:
            run.text = run.text.replace(find, new)
    if find not in paragraph.text:
        return
    # The text runs across differently formatted pieces: the paragraph keeps
    # its first piece's formatting for the whole.
    if any(isinstance(item, Hyperlink) for item in paragraph.iter_inner_content()):
        raise ContentError(
            "the text runs across a link in the document; replace a shorter "
            "piece that does not include the link."
        )
    runs = paragraph.runs
    runs[0].text = paragraph.text.replace(find, new)
    for run in runs[1:]:
        run.text = ""


def edit_docx(
    data: bytes,
    *,
    find: str | None,
    replace: str | None,
    replace_all: bool = False,
    append: str | None = None,
) -> tuple[bytes, int, int]:
    """The edited file, how many matches were replaced, and lines appended."""

    from docx import Document

    document = Document(io.BytesIO(data))
    count = 0
    if find:
        paragraphs = _paragraphs(document)
        wanted = find
        count = sum(paragraph.text.count(wanted) for paragraph in paragraphs)
        if count == 0 and plain(find) and plain(find) != find:
            # The model copied office_read's Markdown: the file holds plain text.
            wanted = plain(find)
            count = sum(paragraph.text.count(wanted) for paragraph in paragraphs)
        if count == 0:
            raise ContentError(
                "the text to replace was not found. Read the file with "
                "office_read and copy the text exactly, within one paragraph."
            )
        if count > 1 and not replace_all:
            raise ContentError(
                f"the text appears {count} times. Give more of the text around "
                "it so it is found once, or set all to true."
            )
        new = plain(replace or "") if wanted != find else (replace or "")
        for paragraph in paragraphs:
            if wanted in paragraph.text:
                _replace_in(paragraph, wanted, new)
    appended = 0
    if append:
        lines = parse_lines(append)
        appended = sum(1 for line in lines if line.kind != "blank")
        add_lines(document, lines)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue(), count, appended


# -- Excel and PowerPoint (libraries imported on first use) --------------------


def _sheet_title(text: str, taken: set[str]) -> str:
    title = _SHEET_FORBIDDEN.sub(" ", plain(text)).strip(" '")[:31] or "Sheet"
    base, number = title, 2
    while title.lower() in taken:
        suffix = f" ({number})"
        title = base[: 31 - len(suffix)] + suffix
        number += 1
    taken.add(title.lower())
    return title


def _cell(text: str) -> Any:
    value = plain(text) if not text.startswith("=") else text.strip()
    if value.startswith("="):
        if _OUTSIDE.search(value):
            raise ContentError(
                f"the formula {value[:60]} reaches outside the workbook, which Flow "
                "does not write."
            )
        return value
    if _NUMBER.fullmatch(value):
        number = value.replace(",", "")
        return float(number) if "." in number else int(number)
    return value


def xlsx_bytes(lines: list[Line]) -> bytes:
    openpyxl = office_module("xlsx")
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    taken: set[str] = set()
    used = False
    sheet.title = "Sheet1"
    for line in lines:
        if line.kind == "heading":
            if used:
                sheet = workbook.create_sheet()
                used = False
            sheet.title = _sheet_title(line.text, taken)
            continue
        if line.kind in ("blank", "rule"):
            continue
        values = (
            [_cell(cell) for cell in line.cells]
            if line.kind == "row"
            else [plain(line.text)]
        )
        sheet.append(values)
        used = True
    out = io.BytesIO()
    workbook.save(out)
    return bytes(out.getvalue())


def pptx_bytes(lines: list[Line]) -> bytes:
    pptx = office_module("pptx")
    presentation = pptx.Presentation()
    layout = presentation.slide_layouts[1]
    body: Any = None
    fresh = False

    def new_slide(title: str) -> Any:
        slide = presentation.slides.add_slide(layout)
        slide.shapes.title.text = title
        return slide.placeholders[1].text_frame

    for line in lines:
        if line.kind == "heading":
            body, fresh = new_slide(plain(line.text)), True
            continue
        if line.kind in ("blank", "rule"):
            continue
        if body is None:
            body, fresh = new_slide(""), True
        text = (
            " | ".join(plain(c) for c in line.cells)
            if line.kind == "row"
            else plain(line.text)
        )
        paragraph = body.paragraphs[0] if fresh else body.add_paragraph()
        fresh = False
        paragraph.text = text
        paragraph.level = (
            min(max(line.level, 0), 4)
            if line.kind
            in (
                "bullet",
                "number",
            )
            else 0
        )
    out = io.BytesIO()
    presentation.save(out)
    return bytes(out.getvalue())


__all__ = [
    "add_lines",
    "build",
    "docx_bytes",
    "edit_docx",
    "pptx_bytes",
    "xlsx_bytes",
]
