"""Deterministic, provenance-checked synthesis scaffolding."""

from __future__ import annotations

import re
from typing import Any

from ..base import Tool, ToolContext, ToolResult


def invalid_citations(markdown: str, source_count: int) -> list[int]:
    cited = {int(value) for value in re.findall(r"\[(\d+)\]", markdown)}
    return sorted(number for number in cited if number < 1 or number > source_count)


class SynthesizeTool(Tool):
    name = "synthesize"
    description = (
        "Assemble fetched, source-grounded notes into numbered citation scaffolding. "
        "Optionally validate a draft_markdown's citation markers."
    )
    parameters = {
        "type": "object",
        "properties": {
            "draft_markdown": {
                "type": "string",
                "description": "Optional report draft whose [n] citations should be validated.",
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
                    f"notes {ungrounded} do not reference fetched sources and cannot be cited."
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
                f"Now write the report: {len(notes)} notes across {len(sources)} sources. "
                "Cite each claim with its [n], and do not introduce uncited factual claims.",
            ]
        )
        return ToolResult.success("\n".join(lines))
