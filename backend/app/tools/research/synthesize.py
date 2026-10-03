"""Deterministic, provenance-checked synthesis scaffolding."""

from __future__ import annotations

import re
from typing import Any, ClassVar

from ..base import Tool, ToolContext, ToolResult

#: The shape of a report someone can act on.
#:
#: Prose with citations says what was found. It does not say how well each
#: finding is supported, or what is still unknown -- and those are exactly the
#: two things a reader deciding on the basis of the report needs. Splitting
#: findings from evidence also makes an unsupported claim visible: it is the one
#: with no row in the table.
ANALYST_OUTLINE: tuple[str, ...] = (
    "## Question",
    "Restate precisely what was asked, including any scope you had to assume.",
    "",
    "## Key findings",
    "The answer, as a short list. One finding per line, each carrying its [n].",
    "",
    "## Evidence",
    "A table with columns: Claim | Source | What the source actually says.",
    "Quote or closely paraphrase the source; do not restate your own finding.",
    "",
    "## Confidence",
    "High, Medium or Low, and the reason -- how many independent sources agree,",
    "how directly they address the question, and how recent they are.",
    "",
    "## Gaps and next steps",
    "What this research did not settle, and what would settle it. Say so",
    "explicitly rather than leaving a reader to infer completeness.",
)


def invalid_citations(markdown: str, source_count: int) -> list[int]:
    cited = {int(value) for value in re.findall(r"\[(\d+)\]", markdown)}
    return sorted(number for number in cited if number < 1 or number > source_count)


class SynthesizeTool(Tool):
    name = "synthesize"
    description = (
        "Assemble fetched, source-grounded notes into numbered citation scaffolding. "
        "Optionally validate a draft_markdown's citation markers."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "draft_markdown": {
                "type": "string",
                "description": (
                    "Optional report draft whose [n] citations should be validated."
                ),
            }
        },
        "required": [],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.notes is None:
            return ToolResult.failure("no notes store is configured for this run.")
        notes = ctx.notes.run_notes()
        if not notes:
            return ToolResult.failure(
                "no notes to synthesize yet — search, read pages, and save_note first."
            )
        if ctx.notes.grounding_active:
            ungrounded = [note.id for note in notes if note.source_id is None]
            if ungrounded:
                return ToolResult.failure(
                    f"notes {ungrounded} do not reference fetched "
                    f"sources and cannot be cited."
                )

        sources = ctx.notes.run_unique_sources()
        source_index = {source: index + 1 for index, source in enumerate(sources)}
        draft = str(args.get("draft_markdown") or "")
        invalid = invalid_citations(draft, len(sources)) if draft else []
        if invalid:
            return ToolResult.failure(
                f"draft contains citations with no fetched source: {invalid}. "
                f"Valid citation numbers are 1-{len(sources)}."
            )

        lines = ["## Notes grouped for synthesis", ""]
        for source in sources:
            number = source_index[source]
            lines.append(f"[{number}] {source}")
            for note in notes:
                if note.source == source:
                    lines.append(f"    - {note.text}")
                    if note.excerpt:
                        lines.append(f"      Evidence: “{note.excerpt}”")
            lines.append("")
        lines.append("## Source list (use these [n] markers for inline citations)")
        for source in sources:
            lines.append(f"[{source_index[source]}] {source}")
        lines.extend(
            [
                "",
                f"Now write the report from these {len(notes)} notes across "
                f"{len(sources)} sources, under these headings:",
                "",
                *ANALYST_OUTLINE,
                "",
                "Cite each claim with its [n], and do not introduce uncited factual "
                "claims.",
            ]
        )
        return ToolResult.success("\n".join(lines))
