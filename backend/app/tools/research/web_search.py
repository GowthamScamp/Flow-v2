"""web_search — query the web via the selected provider (Tavily or mock)."""

from __future__ import annotations

from typing import Any

from ..base import Tool, ToolContext, ToolResult


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for a query and return a ranked list of results (title, URL, "
        "snippet). Use one focused search per sub-question, then fetch_page the most "
        "relevant URLs to read them in full."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
            "max_results": {"type": "integer", "description": "How many results (1–10, default 5)."},
        },
        "required": ["query"],
    }

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.search_provider is None:
            return ToolResult.failure("no search provider is configured for this run.")
        query = str(args["query"]).strip()
        if not query:
            return ToolResult.failure("query must not be empty.")
        max_results = _int(args.get("max_results"), 5)

        try:
            results = await ctx.search_provider.search(query, max_results=max_results)
        except Exception as exc:  # e.g. SearchError — surface, don't crash the loop
            return ToolResult.failure(f"search failed: {exc}")

        if not results:
            return ToolResult.success(f"No results for “{query}”.")

        lines = []
        for i, r in enumerate(results, start=1):
            lines.append(f"{i}. {r.title}\n   {r.url}\n   {r.snippet}")
        return ToolResult.success("\n".join(lines))


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback
