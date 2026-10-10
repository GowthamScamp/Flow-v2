"""Report export: Markdown, HTML, PDF and DOCX from one block parser.

Reports are Markdown the model wrote and the pipeline checked. One small
parser turns them into blocks -- headings, paragraphs, lists, block quotes,
code and tables -- and each renderer draws the same blocks, so a table is a
table in every format (B-025) rather than a run of pipes.
"""

from __future__ import annotations

import html
import io
import re
from dataclasses import dataclass, field
from typing import Literal

BlockKind = Literal[
    "heading", "paragraph", "bullet", "number", "quote", "code", "table"
]


@dataclass
class Block:
    kind: BlockKind
    text: str = ""
    level: int = 0
    rows: list[list[str]] = field(default_factory=list)


_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
_NUMBERED = re.compile(r"^\s*\d+[.)]\s+")


def _cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_blocks(markdown: str) -> list[Block]:
    blocks: list[Block] = []
    lines = markdown.splitlines()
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
        if stripped.startswith("```"):
            flush()
            code: list[str] = []
            index += 1
            while index < len(lines) and not lines[index].strip().startswith("```"):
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
        elif stripped.startswith(("- ", "* ", "+ ")):
            flush()
            blocks.append(Block("bullet", stripped[2:].strip()))
        elif _NUMBERED.match(stripped):
            flush()
            blocks.append(Block("number", _NUMBERED.sub("", stripped, count=1)))
        elif stripped.startswith(">"):
            flush()
            blocks.append(Block("quote", stripped.lstrip("> ").strip()))
        elif not stripped:
            flush()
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


_LINK = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_INLINE = re.compile(
    r"(`[^`]+`)"
    r"|(\*\*[^*]+\*\*)"
    r"|(\*[^*]+\*)"
    r"|(\[[^\]]+\]\(https?://[^)\s]+\))"
    r"|(<https?://[^>\s]+>)"
)


def parse_inline(text: str) -> list[Span]:
    spans: list[Span] = []
    position = 0
    for match in _INLINE.finditer(text):
        if match.start() > position:
            spans.append(Span(text[position : match.start()]))
        token = match.group(0)
        if token.startswith("`"):
            spans.append(Span(token[1:-1], code=True))
        elif token.startswith("**"):
            spans.append(Span(token[2:-2], bold=True))
        elif token.startswith("*"):
            spans.append(Span(token[1:-1], italic=True))
        elif token.startswith("["):
            link = _LINK.match(token)
            spans.append(
                Span(link.group(1), link=link.group(2)) if link else Span(token)
            )
        else:
            url = token[1:-1]
            spans.append(Span(url, link=url))
        position = match.end()
    if position < len(text):
        spans.append(Span(text[position:]))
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


def markdown_to_html(title: str, markdown: str) -> str:
    out: list[str] = []
    open_list: str | None = None
    for block in parse_blocks(markdown):
        wanted = {"bullet": "ul", "number": "ol"}.get(block.kind)
        if open_list and wanted != open_list:
            out.append(f"</{open_list}>")
            open_list = None
        if wanted and open_list != wanted:
            out.append(f"<{wanted}>")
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
        "h1,h2,h3,h4{line-height:1.25;margin-top:1.7em}h1{font-size:2.1em}"
        "h2{border-bottom:1px solid #ddd;padding-bottom:.25em}"
        "pre{overflow:auto;border-radius:8px;padding:16px;"
        "background:#15171b;color:#eee}"
        "code{font-family:ui-monospace,monospace}a{color:#4f46b8}"
        "blockquote{margin:1em 0;padding:.4em 1em;border-left:3px solid #c9c9d1;"
        "color:#4a4b52}"
        "table{border-collapse:collapse;width:100%;margin:1em 0;font-size:.92em}"
        "th,td{border:1px solid #d8d8de;padding:6px 8px;text-align:left;"
        "vertical-align:top}th{background:#f2f2f5}</style></head>"
        f"<body><h1>{html.escape(title)}</h1>{''.join(out)}</body></html>"
    )


# -- PDF -------------------------------------------------------------------------


def _pdf_text(value: str) -> str:
    # Built-in Helvetica/Courier are deterministic in packaged builds. Replace
    # unsupported glyphs instead of rendering black boxes.
    return value.replace("\u2011", "-").encode("cp1252", "replace").decode("cp1252")


def _inline_pdf(text: str) -> str:
    parts = []
    for span in parse_inline(text):
        value = html.escape(_pdf_text(span.text))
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


def render_pdf(title: str, markdown: str) -> bytes:
    """Render a paginated PDF report with safe built-in fonts."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import (
        BaseDocTemplate,
        Flowable,
        Paragraph,
        Preformatted,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=20 * mm,
        leftMargin=20 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=title,
        author="open Friday",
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
        Paragraph(html.escape(_pdf_text(title)), title_style),
        Spacer(1, 3 * mm),
    ]
    width = A4[0] - 40 * mm
    number = 0
    for block in parse_blocks(markdown):
        if block.kind != "number":
            number = 0
        if block.kind == "heading":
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
            number += 1
            story.append(Paragraph(f"{number}. " + _inline_pdf(block.text), body))
        elif block.kind == "quote":
            story.append(Paragraph(_inline_pdf(block.text), quote))
        elif block.kind == "code":
            story.append(Preformatted(_pdf_text(block.text), code_style))
        elif block.kind == "table":
            columns = max(len(row) for row in block.rows)
            data = [
                [Paragraph(_inline_pdf(value), cell) for value in row]
                for row in block.rows
            ]
            table = Table(data, colWidths=[width / columns] * columns, repeatRows=1)
            table.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8d8de")),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f2f2f5")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ]
                )
            )
            story.extend([table, Spacer(1, 3 * mm)])

    def footer(canvas: Canvas, doc: BaseDocTemplate) -> None:
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#777980"))
        canvas.drawCentredString(
            A4[0] / 2, 9 * mm, f"open Friday research report - {doc.page}"
        )
        canvas.restoreState()

    document.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


# -- DOCX ------------------------------------------------------------------------


def render_docx(title: str, markdown: str) -> bytes:
    """A Word document with real headings, lists and tables."""

    from docx import Document
    from docx.shared import Pt
    from docx.text.paragraph import Paragraph as DocxParagraph

    document = Document()
    document.core_properties.title = title[:255]
    document.core_properties.author = "open Friday"
    document.add_heading(title, level=0)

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

    for block in parse_blocks(markdown):
        if block.kind == "heading":
            document.add_heading(block.text, level=min(max(block.level, 1), 4))
        elif block.kind == "paragraph":
            add_runs(document.add_paragraph(), block.text)
        elif block.kind == "bullet":
            add_runs(document.add_paragraph(style="List Bullet"), block.text)
        elif block.kind == "number":
            add_runs(document.add_paragraph(style="List Number"), block.text)
        elif block.kind == "quote":
            add_runs(document.add_paragraph(style="Quote"), block.text)
        elif block.kind == "code":
            paragraph = document.add_paragraph()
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


__all__ = ["markdown_to_html", "parse_blocks", "render_docx", "render_pdf"]
