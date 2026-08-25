"""web_search — query the web via the selected provider.

Plain providers (Tavily, SearXNG, DuckDuckGo) return a ranked result list.
Answer-capable providers (Perplexica) additionally return a synthesized answer;
its cited sources are registered into the notes store — and persisted through
``ctx.persist_source`` — so the provenance/citation pipeline treats them exactly
like fetched pages. The answer itself is presented as a *lead to verify*, never
as evidence.
"""

from __future__ import annotations

from typing import Any

from ...search.base import AnswerSearchProvider
from ..base import Tool, ToolContext, ToolResult


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for a query and return a ranked list of results (title, URL, "
        "snippet). Some providers also return a synthesized answer with registered "
        "sources — treat that answer as a lead and verify load-bearing claims with "
        "fetch_page before citing. Use one focused search per sub-question, then "
        "fetch_page the most relevant URLs to read them in full."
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

        answer: str | None = None
        provider_label = ctx.search_provider.name
        try:
            if isinstance(ctx.search_provider, AnswerSearchProvider):
                response = await ctx.search_provider.search_with_answer(
                    query, max_results=max_results
                )
                results = response.results
                answer = response.answer
                provider_label = response.provider_name or provider_label
            else:
                results = await ctx.search_provider.search(query, max_results=max_results)
        except Exception as exc:  # e.g. SearchError — surface, don't crash the loop
            return ToolResult.failure(f"search failed: {exc}")

        if not results and not answer:
            return ToolResult.success(f"No results for “{query}”.")

        if answer is None:
            lines = []
            for i, r in enumerate(results, start=1):
                lines.append(f"{i}. {r.title}\n   {r.url}\n   {r.snippet}")
            return ToolResult.success("\n".join(lines))

        # Answer path: register the cited sources so they are citeable evidence
        # candidates, mirroring the fetch_page provenance flow (including the
        # per-run source cap). fetch_page later replaces a snippet-only source
        # with the full page content in place.
        source_lines: list[str] = []
        for r in results:
            registered_id: int | None = None
            if ctx.notes is not None:
                over_cap = (
                    ctx.max_sources is not None
                    and len(ctx.notes.run_sources()) >= ctx.max_sources
                    and not (
                        (existing := ctx.notes.source_for(r.url)) is not None
                        and ctx.notes.source_fetched_this_run(existing)
                    )
                )
                if not over_cap:
                    source = ctx.notes.register_source(
                        r.url, r.snippet, title=r.title
                    )
                    registered_id = source.id
                    if ctx.persist_source is not None:
                        await ctx.persist_source(source, "text/html")
            marker = f"[s{registered_id}]" if registered_id is not None else "[unregistered]"
            source_lines.append(f"{marker} {r.title} — {r.url}\n     {r.snippet}")

        parts = [
            f"Synthesized answer (provider: {provider_label} — treat as a lead; "
            "verify load-bearing claims with fetch_page before citing):",
            answer,
        ]
        if source_lines:
            parts.append("")
            parts.append("Sources (registered for citation):")
            parts.extend(source_lines)
        return ToolResult.success("\n".join(parts))


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback
