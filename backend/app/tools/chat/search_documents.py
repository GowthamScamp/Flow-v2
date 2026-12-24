"""search_documents — retrieve passages from the user's own document library.

Chat mode had no retrieval. A file reached the model by being pasted into the
prompt and cut off at twelve thousand characters, so anything longer could not
be asked about at all. This lets the model pull only the passages that bear on
the question, from documents that persist across conversations.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ...logging_security import reported_failure
from ..base import Tool, ToolContext, ToolResult

_MIN_LIMIT = 1
_MAX_LIMIT = 10
_DEFAULT_LIMIT = 5


class SearchDocumentsTool(Tool):
    name = "search_documents"
    description = (
        "Search the user's document library and return the passages most relevant "
        "to a question, each tagged with the document it came from. Use this "
        "whenever the answer might be in something the user has added -- a "
        "handbook, a specification, notes, a PDF -- rather than answering from "
        "general knowledge. Cite the document by the title shown."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": (
                    "What to look for, phrased as the question being answered."
                ),
            },
            "limit": {
                "type": "integer",
                "description": (
                    f"How many passages ({_MIN_LIMIT}-{_MAX_LIMIT}, "
                    f"default {_DEFAULT_LIMIT})."
                ),
            },
        },
        "required": ["query"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.library is None:
            return ToolResult.failure(
                "no document library is available for this run. Semantic memory "
                "is switched off in Settings > Vector memory."
            )
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult.failure("query must not be empty.")

        raw = args.get("limit")
        limit = (
            raw
            if isinstance(raw, int)
            and not isinstance(raw, bool)
            and _MIN_LIMIT <= raw <= _MAX_LIMIT
            else _DEFAULT_LIMIT
        )

        try:
            hits = await ctx.library.search(query, limit=limit)
        except Exception as exc:  # surfaced as an observation, never a crash
            return ToolResult.failure(f"document search failed: {exc}")

        if not hits:
            return ToolResult.success(
                f"No passages in the library matched “{query}”. The library may "
                "not contain anything on this topic."
            )

        if ctx.taint is not None:
            # Work: a file's words are not the user's (access/taint.py), as when
            # office_read opens it. The library also keeps web pages.
            for title in dict.fromkeys(hit.title for hit in hits):
                ctx.taint.mark("file", title)
        lines = [f"{len(hits)} passage(s) from the document library:", ""]
        # One announcement per document, not per passage: five passages from one
        # handbook are one citation, and five chips saying the same thing would
        # read as five sources.
        announced: set[str] = set()
        for hit in hits:
            lines.append(f"[{hit.document_id}] {hit.title}")
            lines.append(f"    {hit.text}")
            lines.append("")
            if ctx.cite_document is not None and hit.document_id not in announced:
                announced.add(hit.document_id)
                # A failed announcement must not lose the answer: the chip is a
                # convenience, the passages are the result.
                with reported_failure("execute"):
                    await ctx.cite_document(hit.document_id, hit.title)
        lines.append(
            "Cite the document by its title. If none of these actually answer the "
            "question, say so rather than stretching them to fit."
        )
        return ToolResult.success("\n".join(lines))
