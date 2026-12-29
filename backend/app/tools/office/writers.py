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
from collections.abc import Iterator
from typing import TYPE_CHECKING, Any

from .formats import OfficeKind, office_module
from .markdown import ContentError, Line, clean, parse_lines, plain

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument
    from docx.table import Table
    from docx.text.paragraph import Paragraph

#: Formula functions that reach outside the workbook, DDE's ``cmd|'...'``, and a cell of
#: another workbook: ``[a.xlsx]S!A1``, or in quotes with its folder in front. In there
#: a quote is written twice.
_OUTSIDE = re.compile(
    r"\b(WEBSERVICE|FILTERXML|HYPERLINK|RTD|DDE|DDEAUTO|CALL|REGISTER|EXEC|"
    r"IMPORTXML|IMPORTDATA|IMPORTHTML|IMPORTRANGE|IMAGE)\s*\(|\|"
    r"|\[[^\]]+\][\w .()-]*'?!"
    r"|'(?:[^']|''){0,400}[\\/\[](?:[^']|''){0,400}'!",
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


#: Points a heading's text is, by level, in a document without heading styles.
_HEADING_POINTS = {1: 16, 2: 14, 3: 12}


def _has_style(document: DocxDocument, name: str) -> bool:
    try:
        document.styles[name]
    except KeyError:
        return False
    return True


def _heading(document: DocxDocument, line: Line) -> None:
    """A heading. A document Word made names only the styles it has used, so one
    without this one gets it, and it still shows in Word's outline."""

    level = min(max(line.level, 1), 9)
    name = f"Heading {level}"
    if not _has_style(document, name):
        from docx.enum.style import WD_STYLE_TYPE
        from docx.oxml import OxmlElement
        from docx.oxml.ns import qn
        from docx.shared import Pt

        style = document.styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH, builtin=True)
        style.font.bold = True
        style.font.size = Pt(_HEADING_POINTS.get(level, 11))
        style.paragraph_format.space_before = Pt(12)
        style.paragraph_format.keep_with_next = True
        outline = OxmlElement("w:outlineLvl")
        outline.set(qn("w:val"), str(level - 1))
        style.element.get_or_add_pPr().append(outline)
    _add_runs(document.add_paragraph(style=name), line.text)


def _list_item(document: DocxDocument, line: Line, number: int) -> None:
    """A list item, by the document's own list style or, without one, by hand."""

    base = "List Bullet" if line.kind == "bullet" else "List Number"
    for name in (_list_style(base, line.level), base):
        if _has_style(document, name):
            _add_runs(document.add_paragraph(style=name), line.text)
            return
    from docx.shared import Pt

    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(18 * (line.level + 1))
    paragraph.paragraph_format.first_line_indent = Pt(-18)
    paragraph.add_run("•\t" if line.kind == "bullet" else f"{number}.\t")
    _add_runs(paragraph, line.text)


def _quote(document: DocxDocument, line: Line) -> None:
    if _has_style(document, "Quote"):
        _add_runs(document.add_paragraph(style="Quote"), line.text)
        return
    from docx.shared import Pt

    paragraph = document.add_paragraph()
    paragraph.paragraph_format.left_indent = Pt(24)
    _add_runs(paragraph, line.text)
    for run in paragraph.runs:
        run.italic = True


def _rule_table(document: DocxDocument, table: Table) -> None:
    """Lines around the cells, by style or, without it, on the table itself."""

    if _has_style(document, "Table Grid"):
        table.style = "Table Grid"
        return
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        line = OxmlElement(f"w:{edge}")
        for key, value in (("val", "single"), ("sz", "4"), ("color", "auto")):
            line.set(qn(f"w:{key}"), value)
        borders.append(line)
    # Where the format has it: Word can call a table in another order damaged.
    after = ("w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook")
    table._tbl.tblPr.insert_element_before(borders, *after)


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
        _rule_table(document, table)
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

    number = 0
    for line in lines:
        number = number + 1 if line.kind == "number" else 0
        if line.kind == "rule":
            header = header or len(rows) == 1
            continue
        if line.kind == "row":
            rows.append(line.cells)
            continue
        flush()
        if line.kind == "heading":
            _heading(document, line)
        elif line.kind in ("bullet", "number"):
            _list_item(document, line, number)
        elif line.kind == "quote":
            _quote(document, line)
        elif line.kind == "text":
            _add_runs(document.add_paragraph(), line.text)
    flush()


def _paragraphs(document: DocxDocument) -> list[Paragraph]:
    found = list(document.paragraphs)
    # A merged cell appears once per column it spans; its XML element is the
    # same each time (held here, so lxml keeps one proxy for it).
    seen: dict[int, object] = {}
    tables = list(document.tables)
    while tables:
        for row in tables.pop(0).rows:
            for cell in row.cells:
                element = cell._tc
                if id(element) in seen:
                    continue
                seen[id(element)] = element
                found += cell.paragraphs
                tables += cell.tables
    return found


#: What of a piece of Word text is text: letters, tabs and line ends. The rest of
#: it (a picture, a page break, a footnote's mark) has none.
_TEXT_PARTS = "w:br | w:cr | w:noBreakHyphen | w:ptab | w:t | w:tab"


def _put_text(part: Any, text: str, paragraph: Paragraph) -> None:
    """Put ``text`` where ``part`` was, and leave all beside it in its run."""

    from docx.oxml import OxmlElement
    from docx.text.run import Run

    holder: Any = OxmlElement("w:r")
    Run(holder, paragraph).text = text
    for made in list(holder):
        part.addprevious(made)
    part.getparent().remove(part)


def _replace_in(paragraph: Paragraph, find: str, new: str) -> None:
    """Replace every ``find`` in the paragraph as it is now, once each.

    Word cuts a sentence into pieces wherever it was edited or formatted, so a
    match often lies across several. The first piece it touches takes the new
    text, the others lose their part of the old, and nothing else changes: a
    picture or a page break beside the text stays where it is.
    """

    from docx.text.run import Run

    # Each piece, its new text, and where its old text starts in the paragraph.
    # None for the text of a link, which is not a piece of its own here.
    pieces: list[tuple[Any | None, str, int]] = []
    whole = ""
    for item in paragraph.iter_inner_content():
        parts: list[tuple[Any | None, str]] = [(None, item.text)]
        if isinstance(item, Run):
            parts = [(part, str(part)) for part in item._r.xpath(_TEXT_PARTS)]
        for part, text in parts:
            pieces.append((part, text, len(whole)))
            whole += text
    texts = [text for _, text, _ in pieces]
    found: list[int] = []
    at = whole.find(find)
    while at >= 0:
        found.append(at)
        at = whole.find(find, at + len(find))
    # Last first, so that the places still to do have not moved.
    for start in reversed(found):
        end, given = start + len(find), False
        for index, (part, old, begins) in enumerate(pieces):
            if begins >= end or begins + len(old) <= start:
                continue
            if part is None:
                raise ContentError(
                    "the text runs across a link in the document; replace a shorter "
                    "piece that does not include the link."
                )
            first, last = max(start - begins, 0), min(end - begins, len(old))
            texts[index] = (
                texts[index][:first] + ("" if given else new) + texts[index][last:]
            )
            given = True
    for (part, old, _), text in zip(pieces, texts, strict=True):
        if part is not None and text != old:
            _put_text(part, text, paragraph)


def _in_controls(document: DocxDocument) -> Iterator[tuple[str, str]]:
    """The paragraphs in content controls, which ``office_read`` shows and
    ``edit_docx`` does not change, each with what the control is."""

    from docx.oxml.ns import qn

    for control in document.element.body.iter(qn("w:sdt")):
        kinds = control.findall(f"{qn('w:sdtPr')}/.//{qn('w:docPartGallery')}")
        kind = str(kinds[0].get(qn("w:val"))) if kinds else ""
        where = {
            "Cover Pages": "cover page",
            "Table of Contents": "table of contents",
        }.get(kind, "form fields")
        if any(True for _ in control.iterancestors(qn("w:sdt"))):
            continue  # Read with the one around it.
        for held in control.iterchildren(qn("w:sdtContent")):
            for paragraph in list(held.iter(qn("w:p"))) or [held]:
                yield (
                    where,
                    "".join(piece.text or "" for piece in paragraph.iter(qn("w:t"))),
                )


def also_in(data: bytes, text: str) -> list[str]:
    """Where else a Word file holds ``text``: the parts ``edit_docx`` does not
    change, such as a page header."""

    from docx import Document

    from .readers import unread_word

    document = Document(io.BytesIO(data))
    unread = unread_word(document, numbers=True)
    for where, paragraph in _in_controls(document):
        unread.setdefault(where, []).append(paragraph)
    wanted = {text, plain(text)} - {""}
    return [
        where
        for where, paragraphs in unread.items()
        if any(words in paragraph for words in wanted for paragraph in paragraphs)
    ]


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
                "office_read and copy the text exactly, within one paragraph. Text "
                "in a form field, or added as a tracked change, cannot be replaced."
            )
        if count > 1 and not replace_all:
            raise ContentError(
                f"the text appears {count} times. Give more of the text around "
                "it so it is found once, or set all to true."
            )
        new = clean(plain(replace or "") if wanted != find else (replace or ""))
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
    if _NUMBER.fullmatch(value) and not _reads_as_code(value):
        number = value.replace(",", "")
        return float(number) if "." in number else int(number)
    return value


def _reads_as_code(value: str) -> bool:
    """Digits that name something: 02134, +15551234567, a card's 16 digits. As a
    number Excel would drop the zero and the plus, and round after 15 digits."""

    digits = value.lstrip("+-").replace(",", "")
    whole = digits.split(".")[0]
    return (
        value.startswith("+")
        or (len(whole) > 1 and whole.startswith("0"))
        or len(whole) > 15
    )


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
        for index, value in enumerate(values):
            # Only a table's cell holds a formula, and none starts with "==". A
            # line of text like "=== Q1 ===" would be a broken one, and any other
            # would get past the check in _cell.
            if str(value).startswith("=" if line.kind != "row" else "=="):
                cell = openpyxl.cell.Cell(sheet, value=value)
                cell.data_type = "s"
                values[index] = cell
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
    "also_in",
    "build",
    "docx_bytes",
    "edit_docx",
    "pptx_bytes",
    "xlsx_bytes",
]
