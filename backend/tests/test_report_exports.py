"""Exported reports read as they were written: symbols, scripts, tables, links.

Each of these once made an export wrong or fail: "p ≤ 0.05" came out as
"p ? 0.05" in a PDF, a table cell longer than a page or one control character
stopped the export, and a link in Word lost its address.
"""

from __future__ import annotations

import io

import pytest
from docx import Document
from pypdf import PdfReader

from app import reports
from app.reports import (
    listed_sources,
    markdown_to_html,
    parse_blocks,
    render_docx,
    render_pdf,
)


def _pdf_words(data: bytes) -> str:
    return " ".join(
        " ".join(page.extract_text() for page in PdfReader(io.BytesIO(data)).pages)
        .replace("\n", " ")
        .split()
    )


def test_a_pdf_keeps_symbols_or_spells_them(monkeypatch: pytest.MonkeyPatch):
    text = "Held at p ≤ 0.05, from \u22125 °C → 7."

    assert "?" not in _pdf_words(render_pdf("Report ≥ 2", text))

    # A computer with none of the fonts: words that mean the same, never "?".
    monkeypatch.setattr(reports, "_font_with", lambda char: None)
    words = _pdf_words(render_pdf("Report ≥ 2", text))
    assert "p <= 0.05, from -5 °C -> 7." in words and "Report >= 2" in words


def test_a_pdf_says_when_it_cannot_shape_a_script():
    # reportlab sets letters one by one: Arabic and Tamil come out disordered.
    note = "export the report to Word or HTML"
    assert note in _pdf_words(render_pdf("R", "بدأ بناء تاج محل عام 1632."))
    assert note in _pdf_words(render_pdf("R", "செயற்கை நுண்ணறிவு"))
    assert note not in _pdf_words(render_pdf("R", "Plain, café and ≤."))


@pytest.mark.parametrize("render", [render_pdf, render_docx, markdown_to_html])
def test_a_long_cell_and_a_stray_control_character_do_not_stop_an_export(render):
    table = "| a | b |\n|---|---|\n| " + "word " * 4_000 + "| x\x0b\x01 |\n"
    assert render("Title\x00", f"Text \x0c here.\n\n{table}")


def test_long_code_lines_wrap_inside_the_page():
    words = _pdf_words(render_pdf("R", "```\n" + "x" * 200 + "END\n```"))
    assert words.replace(" ", "").count("x") == 200 and "END" in words


def test_arithmetic_is_not_italics_and_an_address_keeps_its_brackets():
    page = markdown_to_html(
        "R",
        "5 * 3 and 4 * 2, but *this* and **that**. "
        "[Mercury](https://en.wikipedia.org/wiki/Mercury_(planet)) is near.",
    )
    assert "5 * 3 and 4 * 2, but <em>this</em> and <strong>that</strong>" in page
    assert 'wiki/Mercury_(planet)">Mercury</a> is near' in page


def test_a_word_file_has_real_links_headings_and_a_count_for_each_list():
    document = Document(
        io.BytesIO(
            render_docx(
                "R",
                "## The **bold** part\n\n1. a\n2. b\n\nText.\n\n1. c\n\n"
                "See [the page](https://example.org/a).",
            )
        )
    )
    heading = next(p for p in document.paragraphs if p.style.name == "Heading 2")
    assert heading.text == "The bold part"
    links = [link for p in document.paragraphs for link in p.hyperlinks]
    assert [(link.address, link.text) for link in links] == [
        ("https://example.org/a", "the page")
    ]
    lists = [
        p._p.pPr.numPr.numId.val
        for p in document.paragraphs
        if p.style.name == "List Number"
    ]
    # One count for a and b, another for c: Word went on with "3." there.
    assert lists[0] == lists[1] != lists[2]


def test_blocks_read_escaped_bars_rules_wrapped_items_and_nested_fences():
    [table] = parse_blocks("| a \\| b | c |\n|---|---|\n| 1 | 2 |")
    assert table.rows == [["a | b", "c"], ["1", "2"]]
    kinds = [block.kind for block in parse_blocks("One\n\n---\n\n* * *\n\nTwo")]
    assert kinds == ["paragraph", "rule", "rule", "paragraph"]
    [item, after] = parse_blocks("- first\n  goes on\n\nAfter")
    assert item.text == "first goes on" and after.kind == "paragraph"
    [code] = parse_blocks("````md\n```py\nx\n```\n````")
    assert code.kind == "code" and code.text == "```py\nx\n```"


def test_a_list_goes_on_counting_after_a_sub_list():
    page = markdown_to_html("R", "1. a\n2. b\n   - x\n3. c")
    assert '<ol start="3"><li>c</li>' in page


def test_the_pipelines_source_list_wins_over_one_the_model_wrote():
    report = "## Sources\n\n[1] Made up — web. <https://made.up/a>\n\n## Sources\n\n"
    [source] = listed_sources(report + "[1] Real — web. <https://real.org/a>\n")
    assert source.url == "https://real.org/a"


@pytest.mark.parametrize("columns", [41, 120])
def test_a_very_wide_table_does_not_stop_a_pdf(columns: int):
    def row(value: str) -> str:
        return "|" + "|".join([value] * columns) + "|"

    assert render_pdf("R", f"{row('a')}\n{row('---')}\n{row('1')}")


@pytest.mark.parametrize("render", [render_pdf, render_docx, markdown_to_html])
def test_half_a_character_pair_does_not_stop_an_export(render):
    made = render("Title", "half \ud83d here")
    assert made if isinstance(made, bytes) else made.encode("utf-8")


def test_the_pdf_footer_names_what_was_exported():
    assert "Flow research report - 1" in _pdf_words(render_pdf("R", "Text."))
    assert "Mine - 1" in _pdf_words(render_pdf("R", "Text.", footer="Mine"))
