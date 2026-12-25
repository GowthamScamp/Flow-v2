"""web_search — query the web via the selected provider.

Every provider (Tavily, Exa, Brave, SearXNG, DuckDuckGo) returns a ranked
result list. Results are leads, never evidence: nothing is registered as a
source until ``fetch_page`` has read the page itself.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ...search.base import SearchFilters, search_with
from ..base import Tool, ToolContext, ToolResult
from .scholarly import ranked_search_lines
from .web_time import within_web_budget


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for a query and return a ranked list of results (title, URL, "
        "snippet). Use one focused search per sub-question, then fetch_page the most "
        "relevant URLs to read them in full before citing them."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
            "max_results": {
                "type": "integer",
                "description": "How many results (1-10, default 5).",
            },
        },
        "required": ["query"],
    }

    def __init__(self) -> None:
        # Searches this turn already ran, whose results the model can still
        # see. A research worker's run is one turn. In chat and coding the tool
        # lives as long as the conversation, and an edit, a regenerate or a
        # compaction can take earlier results out of view (B-107).
        self._searched: set[str] = set()

    def start_turn(self) -> None:
        self._searched.clear()

    async def execute(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        return await within_web_budget(ctx, lambda: self._search(args, ctx))

    async def _search(self, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        if ctx.search_provider is None:
            return ToolResult.failure("no search provider is configured for this run.")
        query = str(args["query"]).strip()
        if not query:
            return ToolResult.failure("query must not be empty.")
        max_results = max(1, min(_int(args.get("max_results"), 5), 10))
        key = " ".join(query.lower().split())
        if key in self._searched:
            # A small local model ran the same search five times and read none
            # of its results; asking again only spends the run and the engine.
            return ToolResult.success(
                f"You already searched for “{query}”; its results are above. "
                "Read the most relevant one with fetch_page, or search for "
                "something different."
            )

        policy = ctx.source_policy
        if policy is not None and not policy.active:
            policy = None
        filters = policy.filters() if policy is not None else None
        if ctx.search_hints is not None:
            filters = (filters or SearchFilters()).tuned(ctx.search_hints)
        try:
            results = await search_with(
                ctx.search_provider, query, max_results=max_results, filters=filters
            )
        except Exception as exc:  # e.g. SearchError — surface, don't crash the loop
            return ToolResult.failure(f"search failed: {exc}")
        # Only a search that answered: a failed one may be asked again later.
        self._searched.add(key)

        # The run's site and date rules, enforced whatever the engine did.
        left_out = 0
        if policy is not None:
            results, left_out = policy.keep(results)
        outside = (
            f"\n({left_out} result{'s' if left_out != 1 else ''} outside this run's "
            "source rules left out.)"
            if left_out
            else ""
        )

        if not results:
            if policy is not None and left_out:
                return ToolResult.success(
                    f"No results for “{query}” within this run's source rules "
                    f"({left_out} outside them). {policy.instructions()}"
                )
            return ToolResult.success(f"No results for “{query}”.")

        # Ordered by relevance, authority and recency, each labelled, so primary
        # and recent sources are read first (spec 7.6); sites the user prefers
        # ahead of the rest.
        lines = ranked_search_lines(
            query,
            results,
            preferred=policy.preferred if policy is not None else None,
        )
        if ctx.taint is not None:
            # Work: titles and snippets are the pages' own words.
            ctx.taint.mark("page", f"search results for {query}")
            # Opening one of them gives away nothing (tools/browser/addresses.py).
            ctx.taint.saw_links("\n".join(result.url for result in results))
        return ToolResult.success("\n".join(lines) + outside)


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback
