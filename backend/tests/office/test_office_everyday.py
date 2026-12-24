"""Office files as people really have them: a Word file cut into pieces by
edits, one that never used a list, a form, tracked changes, a workbook with
formulas or a wrong size, a deck with groups. Each case was once wrong."""

from __future__ import annotations

import io
import os
import zipfile
from pathlib import Path
from typing import Any

import pytest

from app.tools.office.files import OfficeFileError, check_package
from app.tools.office.readers import docx_lines, pptx_lines, read_lines, xlsx_lines
from app.tools.office.tools import OfficeEditTool
from app.tools.office.writers import build, edit_docx

from .helpers import context, make_docx


def _document(*runs: tuple[str, bool]) -> bytes:
    from docx import Document

    document = Document()
    paragraph = document.add_paragraph()
    for text, bold in runs:
        paragraph.add_run(text).bold = bold
    return _bytes(document)


def _bytes(document: Any) -> bytes:
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _runs(data: bytes) -> list[tuple[str, bool]]:
    from docx import Document

    paragraph = Document(io.BytesIO(data)).paragraphs[0]
    return [(run.text, bool(run.bold)) for run in paragraph.runs if run.text]


def test_replacing_a_word_with_text_that_holds_it_replaces_it_once() -> None:
    data = _document(("Use Flow, and Flow again.", False))
    edited, count, _ = edit_docx(
        data, find="Flow", replace="Flow 3.0", replace_all=True
    )
    assert count == 2
    assert _runs(edited) == [("Use Flow 3.0, and Flow 3.0 again.", False)]


def test_text_across_pieces_is_replaced_and_the_rest_keeps_its_look() -> None:
    data = _document(("Total ", False), ("due: ", False), ("$100 ", True), ("ok", True))
    edited, _, _ = edit_docx(data, find="Total due", replace="Amount owed")
    assert _runs(edited) == [
        ("Amount owed", False),
        (": ", False),
        ("$100 ", True),
        ("ok", True),
    ]


def test_every_match_is_replaced_within_and_across_pieces() -> None:
    data = _document(("ab a", False), ("b ab", True))
    edited, count, _ = edit_docx(data, find="ab", replace="x", replace_all=True)
    assert count == 3
    assert _runs(edited) == [("x x", False), (" x", True)]


def test_a_picture_and_a_page_break_beside_the_text_stay() -> None:
    """Both can sit in the same piece as the text, which was made anew whole."""

    from docx import Document
    from docx.enum.text import WD_BREAK
    from docx.oxml import OxmlElement

    document = Document()
    first = document.add_paragraph().add_run("Figure one")
    first._r.append(OxmlElement("w:drawing"))
    second = document.add_paragraph().add_run()
    second.add_break(WD_BREAK.PAGE)
    second.add_text("Chapter one\tof two")
    edited, count, _ = edit_docx(
        _bytes(document), find="one", replace="1\nand", replace_all=True
    )
    assert count == 2
    after = Document(io.BytesIO(edited))
    assert [p.text for p in after.paragraphs] == [
        "Figure 1\nand",
        "Chapter 1\nand\tof two",
    ]
    xml = after.element.body.xml
    assert "<w:drawing/>" in xml
    assert xml.index('<w:br w:type="page"/>') < xml.index("Chapter")


def _plain_document() -> bytes:
    """A Word file as Word itself makes a short one: with only the styles used."""

    from docx import Document
    from docx.oxml.ns import qn

    document = Document()
    document.add_paragraph("Hello")
    styles = document.styles.element
    for style in list(styles):
        name = style.find(qn("w:name"))
        if name is not None and name.get(qn("w:val")) not in ("Normal", "Normal Table"):
            styles.remove(style)
    return _bytes(document)


def test_lines_can_be_added_to_a_file_without_flows_styles() -> None:
    from docx import Document

    lines = (
        "# Next\n- one\n1. first\n2. second\n> said\n| a | b |\n|---|---|\n| 1 | 2 |"
    )
    edited, _, added = edit_docx(
        _plain_document(), find=None, replace=None, append=lines
    )
    assert added == 8
    read, _ = docx_lines(edited)
    # A heading is one again when it is read; lists carry their marks.
    assert read[:6] == ["Hello", "# Next", "• one", "1. first", "2. second", "*said*"]
    assert "| 1 | 2 |" in read
    # Its lines stand where the format has them, or Word calls the file damaged.
    (table,) = Document(io.BytesIO(edited)).tables
    parts = [child.tag.rpartition("}")[2] for child in table._tbl.tblPr]
    assert parts == ["tblW", "tblBorders", "tblLook"]


def test_characters_no_file_can_hold_are_left_out() -> None:
    text = "a\x1b[0m\x0b\ud83dz"
    read, _ = docx_lines(build("docx", text))
    assert read == ["a[0mz"]
    assert build("xlsx", f"| {text} |") and build("pptx", f"# {text}")


def test_digits_that_name_something_stay_as_they_are() -> None:
    import openpyxl

    made = build(
        "xlsx", "| 02134 | +15551234567 | 4111111111111111 | 1,200 | 0.5 | -3 | 0 |"
    )
    sheet = openpyxl.load_workbook(io.BytesIO(made)).active
    assert [cell.value for cell in sheet[1]] == [
        "02134",
        "+15551234567",
        "4111111111111111",
        1200,
        0.5,
        -3,
        0,
    ]


def _workbook() -> bytes:
    import openpyxl

    workbook = openpyxl.Workbook()
    workbook.active.append([1, 2, "=A1+B1"])
    return _bytes(workbook)


def test_a_formula_excel_has_not_worked_out_is_shown() -> None:
    lines, about = xlsx_lines(_workbook())
    assert "| 1 | 2 | =A1+B1 |" in lines
    assert "1 formula" in about


@pytest.mark.parametrize("size", ["A1", "A1:XFD1048576"])
def test_a_wrong_sheet_size_hides_no_cells_and_costs_no_time(size: str) -> None:
    source, out = zipfile.ZipFile(io.BytesIO(_workbook())), io.BytesIO()
    with zipfile.ZipFile(out, "w") as changed:
        for name in source.namelist():
            part = source.read(name)
            if name.endswith("sheet1.xml"):
                assert b'<dimension ref="A1:C1"' in part
                part = part.replace(b'ref="A1:C1"', f'ref="{size}"'.encode(), 1)
            changed.writestr(name, part)
    lines, _ = xlsx_lines(out.getvalue())
    assert "| 1 | 2 | =A1+B1 |" in lines


def test_form_fields_and_tracked_additions_are_read_and_deletions_are_not() -> None:
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    document = Document()
    paragraph = document.add_paragraph("The price is ")
    space = nsdecls("w")
    for part in (
        f"<w:ins {space}><w:r><w:t>200 euros</w:t></w:r></w:ins>",
        f"<w:del {space}><w:r><w:delText>100 euros</w:delText></w:r></w:del>",
        f"<w:sdt {space}><w:sdtContent><w:r><w:t> net</w:t></w:r></w:sdtContent>"
        "</w:sdt>",
    ):
        paragraph._p.append(parse_xml(part))
    document.element.body.insert(
        0,
        parse_xml(
            f"<w:sdt {space}><w:sdtContent><w:p><w:r><w:t>Name: Ana</w:t></w:r></w:p>"
            "</w:sdtContent></w:sdt>"
        ),
    )
    lines, _ = docx_lines(_bytes(document))
    assert lines == ["Name: Ana", "The price is 200 euros net"]


def test_text_in_groups_and_on_both_sides_of_a_break_is_read() -> None:
    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[1])
    slide.shapes.title.text = "Title"
    slide.placeholders[1].text_frame.text = "One\vTwo"
    box = slide.shapes.add_group_shape().shapes.add_textbox(0, 0, Inches(1), Inches(1))
    box.text_frame.text = "Inside a group"
    lines, _ = pptx_lines(_bytes(deck))
    assert lines == ["# Title", "- One Two", "- Inside a group"]


async def test_a_file_with_a_password_says_so() -> None:
    locked = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600
    with pytest.raises(OfficeFileError, match="password"):
        check_package(locked)
    with pytest.raises(OfficeFileError, match="password"):
        await read_lines("docx", locked)


async def test_changing_a_workbook_warns_what_writing_it_again_loses(
    tmp_path: Path,
) -> None:
    ctx, _ = context(tmp_path, "edit")
    refused = await OfficeEditTool().execute(
        {"path": str(tmp_path / "a.xlsx"), "append": "x"}, ctx
    )
    assert not refused.ok and "formulas" in (refused.error or "")


async def test_an_edit_leaves_no_temporary_file(tmp_path: Path) -> None:
    file = make_docx(tmp_path / "plan.docx")
    ctx, _ = context(tmp_path, "edit")
    result = await OfficeEditTool().execute(
        {"path": str(file), "find": "We ship", "replace": "We ship it"}, ctx
    )
    assert result.ok, result.error
    assert os.listdir(tmp_path) == ["plan.docx"]
