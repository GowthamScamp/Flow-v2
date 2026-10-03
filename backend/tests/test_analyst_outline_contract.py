"""The analyst outline is duplicated in the renderer; pin the two together.

`ANALYST_OUTLINE` is prompt text, not an API schema, so there is no generated
client to derive the frontend copy from. A hand-written report and a model
generated one must still land on the same structure, or the export, the
citation map, and what a reader expects to find all depend on who wrote the
report.

This reads the TypeScript file directly rather than trusting a comment.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.tools.research.synthesize import ANALYST_OUTLINE

_OUTLINE_TS = (
    Path(__file__).resolve().parents[2]
    / "frontend"
    / "src"
    / "components"
    / "analystOutline.ts"
)


def _frontend_outline() -> list[str]:
    """The string literals of the exported `ANALYST_OUTLINE` array, in order."""

    source = _OUTLINE_TS.read_text(encoding="utf-8")
    match = re.search(
        r"export const ANALYST_OUTLINE = \[(.*?)\]\.join", source, re.DOTALL
    )
    assert match, "ANALYST_OUTLINE array literal not found in analystOutline.ts"
    # Only the quoted entries; a trailing comma or a comment between them is
    # fine, but anything computed would not be matched and would fail loudly.
    return re.findall(r'"((?:[^"\\]|\\.)*)"', match.group(1))


def test_the_frontend_file_exists_where_this_test_expects_it():
    # A moved file would otherwise make every assertion below vacuous.
    assert _OUTLINE_TS.is_file(), f"missing {_OUTLINE_TS}"


def test_the_two_outlines_are_the_same_text():
    frontend = [
        line.replace('\\"', '"').replace("\\\\", "\\") for line in _frontend_outline()
    ]

    assert frontend == list(ANALYST_OUTLINE), (
        "the analyst outline drifted between backend/app/tools/research/"
        "synthesize.py and frontend/src/components/analystOutline.ts"
    )


def test_the_outline_still_names_every_section_the_report_depends_on():
    # The section headings are the contract with the reader and with the
    # citation map; losing one silently would make a report look complete.
    headings = [line for line in ANALYST_OUTLINE if line.startswith("## ")]

    assert headings == [
        "## Question",
        "## Key findings",
        "## Evidence",
        "## Confidence",
        "## Gaps and next steps",
    ]
