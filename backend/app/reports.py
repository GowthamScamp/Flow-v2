"""Markdown, HTML, and polished desktop PDF report export."""

from __future__ import annotations

import html
import io
import re


def markdown_to_html(title: str, markdown: str) -> str:
    blocks: list[str] = []
    in_code = False
    code: list[str] = []
    for raw in markdown.splitlines():
        if raw.startswith("```"):
            if in_code:
                blocks.append(
                    f"<pre><code>{html.escape(chr(10).join(code))}</code></pre>"
                )
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(raw)
            continue
        escaped = html.escape(raw)
        escaped = re.sub(
            r"\[([^\]]+)\]\((https?://[^)]+)\)",
            r'<a href="\2">\1</a>',
            escaped,
        )
        if raw.startswith("### "):
            blocks.append(f"<h3>{escaped[4:]}</h3>")
        elif raw.startswith("## "):
            blocks.append(f"<h2>{escaped[3:]}</h2>")
        elif raw.startswith("# "):
            blocks.append(f"<h1>{escaped[2:]}</h1>")
        elif raw.startswith(("- ", "* ")):
            blocks.append(f"<p class=bullet>• {escaped[2:]}</p>")
        elif raw.strip():
            blocks.append(f"<p>{escaped}</p>")
    if code:
        blocks.append(f"<pre><code>{html.escape(chr(10).join(code))}</code></pre>")
    return (
        '<!doctype html><html><head><meta charset="utf-8"><title>'
        f"{html.escape(title)}</title>\n"
        "<style>body{max-width:820px;margin:48px auto;padding:0 28px;"
        "color:#202124;font:16px/1.65 system-ui,sans-serif}"
        "h1,h2,h3{line-height:1.25;margin-top:1.7em}h1{font-size:2.1em}"
        "h2{border-bottom:1px solid #ddd;padding-bottom:.25em}"
        "pre{overflow:auto;border-radius:8px;padding:16px;"
        "background:#15171b;color:#eee}"
        "code{font-family:ui-monospace,monospace}a{color:#4f46b8}"
        ".bullet{padding-left:1em}</style></head>"
        f"<body>{''.join(blocks)}</body></html>"
    )


def render_pdf(title: str, markdown: str) -> bytes:
    """Render a paginated PDF report with safe built-in fonts."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfgen.canvas import Canvas
    from reportlab.platypus import (
        BaseDocTemplate,
        Paragraph,
        Preformatted,
        SimpleDocTemplate,
        Spacer,
    )

    output = io.BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=22 * mm,
        leftMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=title,
        author="open Friday",
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            name="ReportTitle",
            parent=styles["Title"],
            fontName="Helvetica-Bold",
            fontSize=22,
            leading=27,
            textColor=colors.HexColor("#24252a"),
            spaceAfter=16,
        )
    )
    styles.add(
        ParagraphStyle(
            name="ReportBody",
            parent=styles["BodyText"],
            fontName="Helvetica",
            fontSize=10.5,
            leading=15,
            textColor=colors.HexColor("#303137"),
            spaceAfter=7,
        )
    )
    styles.add(
        ParagraphStyle(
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
    )
    story = [Paragraph(_pdf_text(title), styles["ReportTitle"]), Spacer(1, 3 * mm)]
    in_code = False
    code: list[str] = []
    for raw in markdown.splitlines():
        if raw.startswith("```"):
            if in_code:
                story.append(
                    Preformatted(_pdf_text("\n".join(code)), styles["ReportCode"])
                )
                code = []
            in_code = not in_code
            continue
        if in_code:
            code.append(raw)
            continue
        if not raw.strip():
            story.append(Spacer(1, 2 * mm))
            continue
        style = styles["ReportBody"]
        content = raw
        if raw.startswith("### "):
            style, content = styles["Heading3"], raw[4:]
        elif raw.startswith("## "):
            style, content = styles["Heading2"], raw[3:]
        elif raw.startswith("# "):
            style, content = styles["Heading1"], raw[2:]
        elif raw.startswith(("- ", "* ")):
            content = f"• {raw[2:]}"
        story.append(Paragraph(html.escape(_pdf_text(content)), style))
    if code:
        story.append(Preformatted(_pdf_text("\n".join(code)), styles["ReportCode"]))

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


def _pdf_text(value: str) -> str:
    # Built-in Helvetica/Courier are deterministic in packaged builds. Replace
    # unsupported glyphs instead of rendering black boxes.
    return value.replace("\u2011", "-").encode("cp1252", "replace").decode("cp1252")


__all__ = ["markdown_to_html", "render_pdf"]
