"""Record a factual note grounded in a fetched source."""

from __future__ import annotations

from typing import Any, ClassVar

from ..base import Tool, ToolContext, ToolResult


class SaveNoteTool(Tool):
    name = "save_note"
    # The excerpt is required, and says so. It used to be advertised as optional
    # while every note in the app -- which always persists research -- was
    # refused without one, so a model following the schema spent its rounds on
    # rejected notes.
    description = (
        "Save a concise fact from a fetched source URL, with the exact supporting "
        "excerpt copied from that page; the excerpt is verified against the fetched "
        "document."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "text": {
                "type": "string",
                "description": "One factual point, in your own words.",
            },
            "source": {
                "type": "string",
                "description": (
                    "The exact fetched source URL, or the reference of one of "
                    "the user's files (attachment:...)."
                ),
            },
            "excerpt": {
                "type": "string",
                "description": (
                    "The sentence(s) supporting the fact, "
                    "copied verbatim from the fetched page."
                ),
            },
            "locator": {
                "type": "string",
                "description": (
                    "Optional: where in the source -- the section heading, page "
                    "or table the excerpt comes from."
                ),
            },
        },
        "required": ["text", "source", "excerpt"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.notes is None:
            return ToolResult.failure("no notes store is configured for this run.")
        text = str(args["text"]).strip()
        source = str(args["source"]).strip()
        excerpt = str(args.get("excerpt") or "").strip() or None
        if not text:
            return ToolResult.failure("note text must not be empty.")
        if not source:
            return ToolResult.failure(
                "a source is required — every note must be attributable."
            )

        fetched = ctx.notes.source_for(source)
        # Backward-compatible for direct/offline stores with no source registry;
        # once fetch_page has registered any source, arbitrary labels/URLs cannot
        # be introduced as citations.
        if ctx.notes.grounding_active and (
            fetched is None or not ctx.notes.source_fetched_this_run(fetched)
        ):
            return ToolResult.failure(
                "source was not fetched in this research "
                "run. Call fetch_page first and "
                "use the exact URL shown in its result."
            )
        if excerpt and fetched is not None:
            normalized_excerpt = " ".join(excerpt.split())
            normalized_content = " ".join(fetched.content.split())
            if normalized_excerpt not in normalized_content:
                return ToolResult.failure(
                    "supporting excerpt was not found in the "
                    "fetched source; do not cite it."
                )
        if ctx.persist_note is not None and not excerpt:
            return ToolResult.failure(
                "a verbatim supporting excerpt is "
                "required for persistent research notes. "
                "Call save_note again with `excerpt` "
                "copied exactly from the fetched page."
            )

        locator = str(args.get("locator") or "").strip() or None
        note = ctx.notes.add(
            text, source, excerpt=excerpt, locator=locator, question=ctx.question
        )
        if ctx.persist_note is not None:
            await ctx.persist_note(note)
        return ToolResult.success(
            f"Saved note #{note.id} (source: {source}). {len(ctx.notes)} notes total."
        )
