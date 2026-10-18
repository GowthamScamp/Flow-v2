"""web_search — query the web via the selected provider.

Plain providers (Tavily, SearXNG, DuckDuckGo) return a ranked result list.
Answer-capable providers (Perplexica) additionally return a synthesized answer;
its cited sources are registered into the notes store — and persisted through
``ctx.persist_source`` — so the provenance/citation pipeline treats them exactly
like fetched pages. The answer itself is presented as a *lead to verify*, never
as evidence.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ...search.base import AnswerSearchProvider, answer_with, search_with
from ..base import Tool, ToolContext, ToolResult
from .scholarly import ranked_search_lines


class WebSearchTool(Tool):
    name = "web_search"
    description = (
        "Search the web for a query and return a ranked list of results (title, URL, "
        "snippet). Some providers also return a synthesized answer with registered "
        "sources — treat that answer as a lead and verify load-bearing claims with "
        "fetch_page before citing. Use one focused search per sub-question, then "
        "fetch_page the most relevant URLs to read them in full."
    )
    parameters: ClassVar[dict[str, object]] = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "The search query."},
            "max_results": {
                "type": "integer",
                "description": "How many results (1-10, default 5).",
            },
            "sources": {
                "type": "array",
                "items": {"type": "string", "enum": ["web", "academic", "discussions"]},
                "description": (
                    "Optional. Narrow this one question to a subset of the corpora "
                    "the user enabled -- 'academic' for peer-reviewed work, "
                    "'discussions' for community threads. Omit to use their full "
                    "configuration. Only some providers support this; it is "
                    "ignored elsewhere."
                ),
            },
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

        scoped, scope_error = _scoped_sources(args.get("sources"), ctx.search_provider)
        if scope_error is not None:
            return ToolResult.failure(scope_error)

        answer: str | None = None
        provider_label = ctx.search_provider.name
        policy = ctx.source_policy
        if policy is not None and not policy.active:
            policy = None
        filters = policy.filters() if policy is not None else None
        try:
            if isinstance(ctx.search_provider, AnswerSearchProvider):
                response = await answer_with(
                    ctx.search_provider,
                    query,
                    max_results=max_results,
                    sources=scoped or None,
                    filters=filters,
                )
                results = response.results
                answer = response.answer
                provider_label = response.provider_name or provider_label
            else:
                results = await search_with(
                    ctx.search_provider, query, max_results=max_results, filters=filters
                )
        except Exception as exc:  # e.g. SearchError — surface, don't crash the loop
            return ToolResult.failure(f"search failed: {exc}")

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

        if not results and not answer:
            if policy is not None and left_out:
                return ToolResult.success(
                    f"No results for “{query}” within this run's source rules "
                    f"({left_out} outside them). {policy.instructions()}"
                )
            return ToolResult.success(f"No results for “{query}”.")

        if answer is None:
            # Ordered by relevance, authority and recency, each labelled, so
            # primary and recent sources are read first (spec 7.6); sites the
            # user prefers ahead of the rest.
            lines = ranked_search_lines(
                query,
                results,
                preferred=policy.preferred if policy is not None else None,
            )
            return ToolResult.success("\n".join(lines) + outside)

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
                    source = ctx.notes.register_source(r.url, r.snippet, title=r.title)
                    registered_id = source.id
                    if ctx.persist_source is not None:
                        await ctx.persist_source(source, "text/html")
            marker = (
                f"[s{registered_id}]" if registered_id is not None else "[unregistered]"
            )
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
        return ToolResult.success("\n".join(parts) + outside)


_KNOWN_SOURCES = ("web", "academic", "discussions")


def _scoped_sources(
    requested: Any, provider: Any
) -> tuple[list[str] | None, str | None]:
    """Validate a per-question narrowing against what the user enabled.

    Returns ``(sources, error)``. Scoping *narrows*: the profile's source list
    is the user's decision, so a request for a corpus they did not enable is
    refused rather than quietly served -- otherwise the setting is advisory and
    the model is the one choosing.
    """

    if requested is None:
        return None, None
    if not isinstance(requested, list) or not requested:
        return None, "sources must be a non-empty list when supplied."
    values = [str(item).strip() for item in requested]
    unknown = [item for item in values if item not in _KNOWN_SOURCES]
    if unknown:
        return None, (
            f"unknown source(s): {', '.join(unknown)}. Valid sources are "
            f"{', '.join(_KNOWN_SOURCES)}."
        )
    configured = getattr(provider, "sources", None)
    if configured is None:
        # A provider with no corpus concept (Tavily, SearXNG, DuckDuckGo).
        # Scoping is meaningless there, not an error.
        return None, None
    allowed = [item for item in values if item in configured]
    refused = [item for item in values if item not in configured]
    if refused:
        return None, (
            f"this search profile is not configured to search: {', '.join(refused)}. "
            f"It is limited to {', '.join(configured)}; change it in "
            "Settings > Research if that is wrong."
        )
    return allowed, None


def _int(value: Any, fallback: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return fallback
    try:
        return int(value)
    except (ValueError, OverflowError):
        return fallback
