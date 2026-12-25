"""Report export: Markdown, HTML, PDF and DOCX from one block parser, and the
report's sources as BibTeX or RIS for a reference manager.

Reports are Markdown the model wrote and the pipeline checked. One small
parser turns them into blocks -- headings, paragraphs, lists, block quotes,
code and tables -- and each renderer draws the same blocks, so a table is a
table in every format (B-025) rather than a run of pipes.
"""

from __future__ import annotations

import html
import io
import os
import re
import threading
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from .text_safety import well_formed

if TYPE_CHECKING:
    from docx.document import Document as DocxDocument

BlockKind = Literal[
    "heading",
    "paragraph",
    "bullet",
    "number",
    "quote",
    "code",
    "table",
    "rule",
    #: What a person typed, line by line: not Markdown.
    "typed",
]


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    #: A heading's level, or the number a numbered item was written with.
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)

    @property
    def words(self) -> str:
        """All its text, a table's cells too."""

        return "\n".join([self.text, *(cell for row in self.rows for cell in row)])


_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_NUMBERED = re.compile(r"^\s*(\d{1,9})[.)]\s+")
_FENCE = re.compile(r"^(`{3,}|~{3,})")
_RULE = re.compile(r"^(?:(?:-\s*){3,}|(?:\*\s*){3,}|(?:_\s*){3,})$")
#: Control characters a fetched page's text can carry. They print nothing, and
#: a Word file may not hold one: a single one made the whole export fail.
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ufffe\uffff]")
_CELL_EDGE = re.compile(r"(?<!\\)\|")


def _cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    # "\|" is a bar inside a cell, not the end of one.
    return [cell.strip().replace("\\|", "|") for cell in _CELL_EDGE.split(stripped)]


def _printable(text: str) -> str:
    text = well_formed(text).replace("\r\n", "\n").replace("\r", "\n")
    return _CONTROL.sub("", text)


def typed_block(text: str) -> Block:
    """``text`` as it was typed: its own line breaks and spaces, and no
    Markdown. A letter's lines ran together, and ``# comment`` was a heading."""

    return Block("typed", _printable(text).strip("\n"))


def _blocks(content: str | Sequence[Block]) -> Sequence[Block]:
    return parse_blocks(content) if isinstance(content, str) else content


def parse_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    lines = _printable(markdown).split("\n")
    index = 0
    paragraph: list[str] = []

    def flush() -> None:
        if paragraph:
            blocks.append(
                Block("paragraph", " ".join(part.strip() for part in paragraph))
            )
            paragraph.clear()

    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        fence = _FENCE.match(stripped)
        if fence:
            flush()
            code: list[str] = []
            index += 1
            # A longer fence holds shorter ones: a code sample in Markdown.
            while index < len(lines) and not (
                lines[index].strip().startswith(fence.group(1))
                and not lines[index].strip().strip(fence.group(1)[0])
            ):
                code.append(lines[index])
                index += 1
            blocks.append(Block("code", "\n".join(code)))
            index += 1
            continue
        if (
            stripped.startswith("|")
            and index + 1 < len(lines)
            and _TABLE_RULE.match(lines[index + 1])
        ):
            flush()
            rows = [_cells(raw)]
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                rows.append(_cells(lines[index]))
                index += 1
            width = max(len(row) for row in rows)
            blocks.append(
                Block("table", rows=[row + [""] * (width - len(row)) for row in rows])
            )
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush()
            blocks.append(
                Block("heading", heading.group(2).strip(), len(heading.group(1)))
            )
        elif _RULE.match(stripped):
            flush()
            blocks.append(Block("rule"))
        elif stripped.startswith(("- ", "* ", "+ ")):
            flush()
            blocks.append(Block("bullet", stripped[2:].strip()))
        elif numbered := _NUMBERED.match(stripped):
            flush()
            blocks.append(
                Block("number", stripped[numbered.end() :], int(numbered.group(1)))
            )
        elif stripped.startswith(">"):
            flush()
            blocks.append(Block("quote", stripped.lstrip("> ").strip()))
        elif not stripped:
            flush()
        elif (
            raw[:1] in " \t"
            and not paragraph
            and index
            and lines[index - 1].strip()
            and blocks
            and blocks[-1].kind in {"bullet", "number"}
        ):
            # The rest of a list item, wrapped onto its own indented line.
            blocks[-1].text += f" {stripped}"
        else:
            paragraph.append(stripped)
        index += 1
    flush()
    return blocks


@dataclass
class Span:
    text: str
    bold: bool = False
    italic: bool = False
    code: bool = False
    link: str | None = None


#: An address may hold one pair of brackets: .../wiki/Mercury_(planet).
_ADDRESS = r"https?://(?:[^\s()]|\([^\s()]*\))+"
_LINK = re.compile(rf"!?\[([^\]]+)\]\(({_ADDRESS})\)")
#: Emphasis touches its words, so "5 * 3 and 4 * 2" is arithmetic, not italics.
_INLINE = re.compile(
    r"(`[^`]+`)"
    r"|((?<!\\)\*\*(?!\s)[^*]+(?<!\s)\*\*)"
    r"|((?<![\\*\w])\*(?![\s*])[^*]+(?<!\s)\*(?![*\w]))"
    rf"|(!?\[[^\]]+\]\({_ADDRESS}\))"
    r"|(<https?://[^>\s]+>)"
)
#: Characters Markdown needs escaped in plain text; the mark is not for reading.
_ESCAPED = re.compile(r"\\([*_#$~<>`|])")


def _unescaped(text: str) -> str:
    return _ESCAPED.sub(r"\1", text)


def parse_inline(text: str) -> list[Span]:
    spans: list[Span] = []
    position = 0
    for match in _INLINE.finditer(text):
        if match.start() > position:
            spans.append(Span(_unescaped(text[position : match.start()])))
        token = match.group(0)
        if token.startswith("`"):
            spans.append(Span(token[1:-1], code=True))
        elif token.startswith("**"):
            spans.append(Span(_unescaped(token[2:-2]), bold=True))
        elif token.startswith("*"):
            spans.append(Span(_unescaped(token[1:-1]), italic=True))
        elif token.startswith(("[", "![")):
            link = _LINK.match(token)
            spans.append(
                Span(link.group(1), link=link.group(2)) if link else Span(token)
            )
        else:
            url = token[1:-1]
            spans.append(Span(url, link=url))
        position = match.end()
    if position < len(text):
        spans.append(Span(_unescaped(text[position:])))
    return spans


# -- HTML ------------------------------------------------------------------------


def _inline_html(text: str) -> str:
    parts = []
    for span in parse_inline(text):
        value = html.escape(span.text)
        if span.code:
            value = f"<code>{value}</code>"
        if span.bold:
            value = f"<strong>{value}</strong>"
        if span.italic:
            value = f"<em>{value}</em>"
        if span.link:
            value = f'<a href="{html.escape(span.link, quote=True)}">{value}</a>'
        parts.append(value)
    return "".join(parts)


def markdown_to_html(title: str, markdown: str | Sequence[Block]) -> str:
    out: list[str] = []
    open_list: str | None = None
    for block in _blocks(markdown):
        wanted = {"bullet": "ul", "number": "ol"}.get(block.kind)
        if open_list and wanted != open_list:
            out.append(f"</{open_list}>")
            open_list = None
        if wanted and open_list != wanted:
            # A list that goes on after a paragraph or a sub-list keeps count.
            start = f' start="{block.level}"' if block.level > 1 else ""
            out.append(f"<{wanted}{start}>")
            open_list = wanted
        if block.kind == "heading":
            level = min(block.level, 4)
            out.append(f"<h{level}>{_inline_html(block.text)}</h{level}>")
        elif block.kind == "paragraph":
            out.append(f"<p>{_inline_html(block.text)}</p>")
        elif block.kind in {"bullet", "number"}:
            out.append(f"<li>{_inline_html(block.text)}</li>")
        elif block.kind == "quote":
            out.append(f"<blockquote>{_inline_html(block.text)}</blockquote>")
        elif block.kind == "rule":
            out.append("<hr>")
        elif block.kind == "typed":
            out.append(f'<p class="typed">{html.escape(block.text)}</p>')
        elif block.kind == "code":
            out.append(f"<pre><code>{html.escape(block.text)}</code></pre>")
        elif block.kind == "table":
            head, *body = block.rows
            out.append(
                "<table><thead><tr>"
                + "".join(f"<th>{_inline_html(cell)}</th>" for cell in head)
                + "</tr></thead><tbody>"
                + "".join(
                    "<tr>"
                    + "".join(f"<td>{_inline_html(cell)}</td>" for cell in row)
                    + "</tr>"
                    for row in body
                )
                + "</tbody></table>"
            )
    if open_list:
        out.append(f"</{open_list}>")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>'
        f"{html.escape(title)}</title>\n"
        "<style>body{max-width:860px;margin:48px auto;padding:0 28px;"
        "color:#202124;font:16px/1.65 system-ui,sans-serif}"
        # Arabic and Hebrew read from the right without the page saying so.
        "h1,h2,h3,h4,p,li,td,th,blockquote{unicode-bidi:plaintext;text-align:start}"
        "h1,h2,h3,h4{line-height:1.25;margin-top:1.7em}h1{font-size:2.1em}"
        "h2{border-bottom:1px solid #ddd;padding-bottom:.25em}"
        "pre{overflow:auto;border-radius:8px;padding:16px;"
        "background:#15171b;color:#eee}"
        "code{font-family:ui-monospace,monospace}a{color:#4f46b8}"
        ".typed{white-space:pre-wrap;overflow-wrap:anywhere}"
        "blockquote{margin:1em 0;padding:.4em 1em;border-left:3px solid #c9c9d1;"
        "color:#4a4b52}"
        "table{border-collapse:collapse;width:100%;margin:1em 0;font-size:.92em}"
        "th,td{border:1px solid #d8d8de;padding:6px 8px;text-align:left;"
        "vertical-align:top}th{background:#f2f2f5}</style></head>"
        f"<body><h1>{html.escape(title)}</h1>{''.join(out)}</body></html>"
    )


# -- PDF -------------------------------------------------------------------------


#: The PDF's own fonts (Helvetica, Courier) hold Western European letters. The
#: rest is drawn with a font of this computer that has it, embedded in the
#: file; only then with words or a "?". A report's "p \u2264 0.05" used to become
#: "p ? 0.05", and one in Hindi or Russian was all question marks.
_FONT_FILES = (
    "arial.ttf",
    "seguisym.ttf",
    "Nirmala.ttc",
    "Nirmala.ttf",
    "LeelawUI.ttf",
    "malgun.ttf",
    "msyh.ttc",
    "simsun.ttc",
    "msgothic.ttc",
    "ebrima.ttf",
    "truetype/dejavu/DejaVuSans.ttf",
    "truetype/noto/NotoSans-Regular.ttf",
    "truetype/noto/NotoSansDevanagari-Regular.ttf",
    "truetype/noto/NotoSansTamil-Regular.ttf",
    "truetype/noto/NotoSansArabic-Regular.ttf",
    "truetype/droid/DroidSansFallbackFull.ttf",
    "truetype/wqy/wqy-zenhei.ttc",
)
#: The same character in the built-in fonts.
_SAME = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u03bc": "\u00b5",
        "\u202f": "\u00a0",
        "\u2007": "\u00a0",
        **dict.fromkeys("\u2002\u2003\u2004\u2005\u2006\u2008\u2009\u200a", " "),
        **dict.fromkeys("\u200b\u2060\ufeff\u200e\u200f"),
    }
)
#: In words, where no font here draws it.
_SPELLED = {
    "\u2212": "-",
    "\u2264": "<=",
    "\u2265": ">=",
    "\u2260": "!=",
    "\u2248": "~",
    "\u2192": "->",
    "\u2190": "<-",
    "\u21d2": "=>",
    "\u221e": "infinity",
    "\u221a": "sqrt",
    "\u2032": "'",
    "\u2033": '"',
    "\u03b1": "alpha",
    "\u03b2": "beta",
    "\u03b3": "gamma",
    "\u03b4": "delta",
    "\u03bb": "lambda",
    "\u03c0": "pi",
    "\u03c3": "sigma",
    "\u0394": "Delta",
    "\u03a9": "Ohm",
}
_font_lock = threading.Lock()
#: Each font file tried so far: its registered name and glyphs, or None.
_fonts: dict[str, tuple[str, frozenset[int]] | None] = {}


def _font_folder() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    return Path("/usr/share/fonts")


def _load_font(file: str) -> tuple[str, frozenset[int]] | None:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFError, TTFont

    path = _font_folder() / file
    if not path.is_file():
        return None
    name = "Flow" + re.sub(r"\W", "", path.stem)
    try:
        font = TTFont(name, str(path))
    except (TTFError, OSError, ValueError, KeyError):
        return None
    pdfmetrics.registerFont(font)
    # Bold and italic text in these scripts is drawn upright.
    pdfmetrics.registerFontFamily(name, name, name, name, name)
    return name, frozenset(font.face.charToGlyph)


def _font_with(char: str) -> str | None:
    """The registered font of this computer that can draw ``char``."""

    for file in _FONT_FILES:
        with _font_lock:
            if file not in _fonts:
                _fonts[file] = _load_font(file)
            font = _fonts[file]
        if font is not None and ord(char) in font[1]:
            return font[0]
    return None


def _built_in(char: str) -> bool:
    try:
        char.encode("cp1252")
    except UnicodeEncodeError:
        return False
    return True


def _pdf_text(value: str) -> str:
    """``value`` as markup for a PDF paragraph, each run in a font that has it."""

    parts: list[str] = []
    run: list[str] = []
    current: str | None = None

    def flush() -> None:
        if run:
            text = html.escape("".join(run))
            parts.append(
                f'<font face="{current}">{text}</font>' if current is not None else text
            )
            run.clear()

    for char in _printable(value).translate(_SAME):
        font = None if _built_in(char) else _font_with(char)
        if font is None and not _built_in(char):
            char = _SPELLED.get(char, "?")
        if font != current:
            flush()
            current = font
        run.append(char)
    flush()
    return "".join(parts)


def _inline_pdf(text: str) -> str:
    parts = []
    for span in parse_inline(text):
        value = _pdf_text(span.text)
        if span.code:
            value = f'<font face="Courier">{value}</font>'
        if span.bold:
            value = f"<b>{value}</b>"
        if span.italic:
            value = f"<i>{value}</i>"
        if span.link:
            target = html.escape(span.link, quote=True)
            value = f'<link href="{target}" color="#4f46b8">{value}</link>'
        parts.append(value)
    return "".join(parts)


#: Scripts whose letters join, stack or run from the right. reportlab draws
#: letters one after the other, so they come out separated or out of order.
_NEEDS_SHAPING = re.compile("[\u0590-\u08ff\u0900-\u0dff\ufb1d-\ufefc]")
_SHAPING_NOTE = (
    "A PDF from Flow cannot join or order the letters of Arabic, Hebrew and "
    "Indian scripts. To read those parts as written, export the report to Word "
    "or HTML."
)
#: Characters of the code font that fit between the margins.
_CODE_COLUMNS = 94


def _typed_pdf(line: str) -> str:
    """A typed line as markup that keeps its spaces, which a PDF paragraph would
    make one. The last of a run stays a plain one, where the line may wrap."""

    text = _pdf_text(line.expandtabs(4)) or " "
    text = re.sub(" (?= )", "\u00a0", text)
    return f"\u00a0{text[1:]}" if text.startswith(" ") else text


def render_pdf(
    title: str,
    markdown: str | Sequence[Block],
    *,
    footer: str = "Flow research report",
) -> bytes:
    """Render a paginated PDF with safe built-in fonts. ``footer`` stands before the
    number on every page."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import (
        BaseDocTemplate,
        Flowable,
        HRFlowable,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
        XPreformatted,
    )

    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=_printable(title),
        author="Flow",
    )
    styles = getSampleStyleSheet()
    body = ParagraphStyle(
        name="ReportBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=10.5,
        leading=15,
        textColor=colors.HexColor("#303137"),
        spaceAfter=7,
    )
    cell = ParagraphStyle(
        name="ReportCell", parent=body, fontSize=8.5, leading=11, spaceAfter=0
    )
    quote = ParagraphStyle(
        name="ReportQuote",
        parent=body,
        leftIndent=10,
        textColor=colors.HexColor("#4a4b52"),
    )
    typed = ParagraphStyle(name="ReportTyped", parent=body, spaceAfter=0)
    code_style = ParagraphStyle(
        name="ReportCode",
        fontName="Courier",
        fontSize=8,
        leading=11,
        leftIndent=7,
        rightIndent=7,
        borderColor=colors.HexColor("#d8d9de"),
        borderWidth=0.5,
        borderPadding=8,
        backColor=colors.HexColor("#f4f4f5"),
        spaceBefore=6,
        spaceAfter=9,
    )
    title_style = ParagraphStyle(
        name="ReportTitle",
        parent=styles["Title"],
        fontName="Helvetica-Bold",
        fontSize=22,
        leading=27,
        textColor=colors.HexColor("#24252a"),
        spaceAfter=16,
    )
    headings = {1: styles["Heading1"], 2: styles["Heading2"], 3: styles["Heading3"]}
    story: list[Flowable] = [
        Paragraph(_pdf_text(title), title_style),
        Spacer(1, 3 * mm),
    ]
    blocks = _blocks(markdown)
    if any(_NEEDS_SHAPING.search(text) for text in (title, *(b.words for b in blocks))):
        story.append(Paragraph(f"<i>{_SHAPING_NOTE}</i>", quote))
    width = A4[0] - 40 * mm
    number = 0
    for block in blocks:
        if block.kind != "number":
            number = 0
        if block.kind == "rule":
            story.append(
                HRFlowable(width="100%", color=colors.HexColor("#d8d8de"), spaceAfter=7)
            )
        elif block.kind == "heading":
            story.append(
                Paragraph(
                    _inline_pdf(block.text),
                    headings.get(block.level, styles["Heading4"]),
                )
            )
        elif block.kind == "paragraph":
            story.append(Paragraph(_inline_pdf(block.text), body))
        elif block.kind == "bullet":
            story.append(Paragraph("• " + _inline_pdf(block.text), body))
        elif block.kind == "number":
            # A list that goes on after a paragraph or a sub-list keeps count.
            number = number + 1 if number else block.level
            story.append(Paragraph(f"{number}. " + _inline_pdf(block.text), body))
        elif block.kind == "quote":
            story.append(Paragraph(_inline_pdf(block.text), quote))
        elif block.kind == "typed":
            # A paragraph for each line, so a long one can go on to the next page.
            story += [
                Paragraph(_typed_pdf(line), typed) for line in block.text.split("\n")
            ]
            story.append(Spacer(1, body.spaceAfter))
        elif block.kind == "code":
            # Long lines wrap: past the margin they were cut off the page.
            wrapped = "\n".join(
                line[at : at + _CODE_COLUMNS]
                for line in block.text.expandtabs(4).split("\n")
                for at in range(0, max(1, len(line)), _CODE_COLUMNS)
            )
            story.append(XPreformatted(_pdf_text(wrapped), code_style))
        elif block.kind == "table":
            columns = max(len(row) for row in block.rows)
            side = min(6, width / columns / 4)
            data = [
                [Paragraph(_inline_pdf(value), cell) for value in row]
                for row in block.rows
            ]
            table = Table(
                data,
                colWidths=[width / columns] * columns,
                repeatRows=1,
                # A row taller than a page goes on to the next one; without
                # this the whole export failed.
                splitInRow=1,
            )
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8d8de")),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f2f2f5")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                        # The usual 6 points leave no room at all in the cells
                        # of a table with some forty columns.
                        ("LEFTPADDING", (0, 0), (-1, -1), side),
                        ("RIGHTPADDING", (0, 0), (-1, -1), side),
                    ]
                )
            )
            story.extend([table, Spacer(1, 3 * mm)])

    def number_page(canvas: Canvas, doc: BaseDocTemplate) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777980"))
        canvas.drawCentredString(A4[0] / 2, 9 * mm, f"{footer} - {doc.page}")
        canvas.restoreState()

    document.build(story, onFirstPage=number_page, onLaterPages=number_page)
    return output.getvalue()


# -- DOCX ------------------------------------------------------------------------


def render_docx(title: str, markdown: str | Sequence[Block]) -> bytes:
    """A Word document with real headings, lists and tables."""

    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor
    from docx.text.paragraph import Paragraph as DocxParagraph

    title = _printable(title)
    document = Document()
    document.core_properties.title = title[:255]
    document.core_properties.author = "Flow"
    document.add_heading(title, level=0)
    body = document.element.body
    end = body.sectPr
    style_ids: dict[str, str] = {}

    def add_paragraph(style: str | None = None) -> DocxParagraph:
        # As ``document.add_paragraph`` does, which reads every style and all that
        # is written so far again for each one: a long task took minutes.
        element: Any = OxmlElement("w:p")
        end.addprevious(element)
        if style is not None:
            if style not in style_ids:
                style_ids[style] = document.styles[style].style_id
            element.style = style_ids[style]
        return DocxParagraph(element, document._body)

    def add_runs(paragraph: DocxParagraph, text: str) -> None:
        for span in parse_inline(text):
            run = paragraph.add_run(span.text)
            run.bold = span.bold or None
            run.italic = span.italic or None
            if span.code:
                run.font.name = "Consolas"
                run.font.size = Pt(9)
            if span.link:
                run.underline = True
                run.font.color.rgb = RGBColor(0x4F, 0x46, 0xB8)
                # A real link: underlined words alone lost the address.
                link = OxmlElement("w:hyperlink")
                link.set(
                    qn("r:id"),
                    paragraph.part.relate_to(
                        span.link, RELATIONSHIP_TYPE.HYPERLINK, is_external=True
                    ),
                )
                run._r.addprevious(link)
                link.append(run._r)

    previous = ""
    numbering: int | None = None
    for block in _blocks(markdown):
        if block.kind == "number" and previous != "number":
            numbering = _numbered_list(document, block.level)
        previous = block.kind
        if block.kind == "heading":
            level = min(max(block.level, 1), 4)
            add_runs(add_paragraph(f"Heading {level}"), block.text)
        elif block.kind == "paragraph":
            add_runs(add_paragraph(), block.text)
        elif block.kind == "typed":
            add_paragraph().add_run(block.text)
        elif block.kind == "bullet":
            add_runs(add_paragraph("List Bullet"), block.text)
        elif block.kind == "number":
            item = add_paragraph("List Number")
            if numbering is not None:
                properties = item._p.get_or_add_pPr().get_or_add_numPr()
                properties.get_or_add_ilvl().val = 0
                properties.get_or_add_numId().val = numbering
            add_runs(item, block.text)
        elif block.kind == "quote":
            add_runs(add_paragraph("Quote"), block.text)
        elif block.kind == "code":
            paragraph = add_paragraph()
            run = paragraph.add_run(block.text)
            run.font.name = "Consolas"
            run.font.size = Pt(9)
        elif block.kind == "table":
            columns = max(len(row) for row in block.rows)
            table = document.add_table(rows=0, cols=columns)
            table.style = "Table Grid"
            for row_index, row in enumerate(block.rows):
                cells = table.add_row().cells
                for column, value in enumerate(row):
                    paragraph = cells[column].paragraphs[0]
                    add_runs(paragraph, value)
                    if row_index == 0:
                        for run in paragraph.runs:
                            run.bold = True
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _numbered_list(document: DocxDocument, start: int) -> int | None:
    """A numbering of its own for one list, from ``start``. Word counts every
    "List Number" paragraph of a document as one list, so a second list went
    on from where the first had ended."""

    style = document.styles["List Number"].element
    properties = style.pPr.numPr if style.pPr is not None else None
    if properties is None or properties.numId is None:
        return None
    numbering = document.part.numbering_part.element
    shared = next(
        (item for item in numbering.num_lst if item.numId == properties.numId.val), None
    )
    if shared is None:
        return None
    own = numbering.add_num(shared.abstractNumId.val)
    own.add_lvlOverride(ilvl=0).add_startOverride(start)
    return int(own.numId)


# -- citations, for reference managers (Zotero, EndNote, Mendeley...) -----------


@dataclass(frozen=True)
class CitedSource:
    """One source of a report, as a reference manager needs it."""

    number: int
    title: str
    url: str | None = None
    #: ``paper``, ``web``, ``file`` (the user's own), ...
    kind: str = "web"
    authors: tuple[str, ...] = ()
    publisher: str | None = None
    #: When it was published, as the source gave it (ISO or a year).
    published: str | None = None
    #: The day it was read, ``YYYY-MM-DD``.
    accessed: str | None = None


_SOURCES_HEADING = re.compile(r"^##\s+Sources\s*$", re.MULTILINE)
_LISTED = re.compile(r"^\[(\d{1,4})\]\s+(.+?)(?:\s+<(\S+)>)?\s*$")
_DATE = re.compile(r"\b((?:19|20)\d{2})(?:-(\d{2}))?(?:-(\d{2}))?\b")
_BIB_SPECIAL = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def listed_sources(markdown: str) -> list[CitedSource]:
    """The sources a report lists under its "## Sources" heading, as the
    pipeline writes them: ``[n] Title — details. <url>``."""

    # The last one: a small model sometimes writes a list of its own first.
    headings = list(_SOURCES_HEADING.finditer(markdown))
    if not headings:
        return []
    match = headings[-1]
    sources: list[CitedSource] = []
    for line in markdown[match.end() :].splitlines():
        if line.startswith("#"):
            break
        item = _LISTED.match(line.strip())
        if item is None:
            continue
        number, text, url = item.groups()
        head, separator, details = text.rpartition(" — ")
        title = head if separator else text
        details = details if separator else ""
        date = _DATE.search(details)
        sources.append(
            CitedSource(
                number=int(number),
                title=title.strip() or f"Source {number}",
                url=url if url and url.lower().startswith("http") else None,
                kind="file" if details.strip().rstrip(".") == "your file" else "web",
                published=date.group(0) if date else None,
            )
        )
    return sources


def _year(source: CitedSource) -> str | None:
    match = _DATE.search(source.published or "")
    return match.group(1) if match else None


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _bib_text(value: str) -> str:
    return "".join(_BIB_SPECIAL.get(char, char) for char in _one_line(value))


def _bib_key(source: CitedSource) -> str:
    stem = source.authors[0].split()[-1] if source.authors else source.title
    words = [
        word
        for word in re.findall(r"[A-Za-z0-9]+", stem.split(",")[0])
        if re.search(r"[A-Za-z]", word)
    ]
    slug = (words[0] if words else "source").lower()[:24]
    return f"{slug}{_year(source) or ''}_{source.number}"


def render_bibtex(sources: list[CitedSource]) -> str:
    """The sources as BibTeX: a paper with a venue is an ``@article``, the
    rest ``@misc`` with its address and the day it was read."""

    entries: list[str] = []
    for source in sources:
        article = source.kind == "paper" and bool(source.publisher)
        fields: list[tuple[str, str]] = [("title", "{" + _bib_text(source.title) + "}")]
        if source.authors:
            fields.append(
                ("author", " and ".join(_bib_text(name) for name in source.authors))
            )
        if source.publisher:
            fields.append(
                ("journal" if article else "publisher", _bib_text(source.publisher))
            )
        if year := _year(source):
            fields.append(("year", year))
        if source.url:
            # Kept verbatim: biblatex and the url package read it as is.
            fields.append(("url", re.sub(r"[\s{}]", "", source.url)))
        if source.accessed:
            fields.append(("urldate", source.accessed))
        note = (
            "Provided by the user"
            if source.kind == "file"
            else f"Accessed {source.accessed}"
            if source.accessed and source.url
            else ""
        )
        if note:
            fields.append(("note", note))
        body = ",\n".join(f"  {name} = {{{value}}}" for name, value in fields)
        entries.append(
            f"@{'article' if article else 'misc'}{{{_bib_key(source)},\n{body}\n}}"
        )
    return "\n\n".join(entries) + ("\n" if entries else "")


def render_ris(sources: list[CitedSource]) -> str:
    """The sources as RIS: ``JOUR`` for a paper, ``ELEC`` for a page and
    ``GEN`` for the user's own file."""

    records: list[str] = []
    for source in sources:
        kind = (
            "JOUR"
            if source.kind == "paper"
            else "GEN"
            if source.kind == "file"
            else "ELEC"
        )
        lines = [f"TY  - {kind}", f"TI  - {_one_line(source.title)}"]
        lines.extend(f"AU  - {_one_line(name)}" for name in source.authors)
        if source.publisher:
            tag = "JO" if source.kind == "paper" else "PB"
            lines.append(f"{tag}  - {_one_line(source.publisher)}")
        if year := _year(source):
            lines.append(f"PY  - {year}")
        date = _DATE.search(source.published or "")
        if date and date.group(2):
            lines.append(f"DA  - {date.group(1)}/{date.group(2)}/{date.group(3) or ''}")
        if source.url:
            lines.append(f"UR  - {source.url}")
        if source.accessed:
            lines.append(f"Y2  - {source.accessed.replace('-', '/')}")
        if source.kind == "file":
            lines.append("N1  - Provided by the user")
        lines.append("ER  - ")
        records.append("\n".join(lines))
    return "\n\n".join(records) + ("\n" if records else "")


__all__ = [
    "CitedSource",
    "listed_sources",
    "markdown_to_html",
    "parse_blocks",
    "render_bibtex",
    "render_docx",
    "render_pdf",
    "render_ris",
    "typed_block",
]
