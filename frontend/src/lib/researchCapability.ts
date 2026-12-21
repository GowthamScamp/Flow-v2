import type { Bootstrap } from "../api/types";

/**
 * How research search will actually behave, for the surfaces that advertise it:
 * today the research new-task screen, before a connection can say so itself.
 *
 * Three states, not two. The UI used to read `selected_search_profile_id`
 * alone and announce "Model knowledge only" whenever it was null -- but the
 * backend chains a built-in no-key DuckDuckGo provider behind the selection
 * (see backend/app/search/select.py::wrap_with_fallback, "no profile at all
 * still yields a DuckDuckGo-backed provider"), and that fallback is on by
 * default. So the most common zero-config case was reported as having no web
 * search at all, while the agent was in fact searching the web.
 */
export interface ResearchCapability {
  /** Class suffix: styles the callout as fully configured, degraded, or off. */
  tone: "verified" | "fallback" | "";
  title: string;
  detail: string;
}

export function researchCapability(settings: Bootstrap["settings"]): ResearchCapability {
  if (settings.research.selected_search_profile_id) {
    return {
      tone: "verified",
      title: "Web verification available",
      detail: "Flow can search, fetch, and cite configured sources.",
    };
  }
  if (settings.research.fallback_enabled) {
    return {
      tone: "fallback",
      title: "Built-in web search",
      detail:
        "No search service is configured, so research falls back to DuckDuckGo. " +
        "It works, but it is best effort: add Tavily, Exa or Brave for reliable results.",
    };
  }
  // Not "model knowledge only": with no web search, a research run still reads
  // key-free scholarly and reference sources (OpenAlex, arXiv), the way the
  // run's own note says (research/ResearchActivity.tsx, NO_WEB_SEARCH).
  return {
    tone: "",
    title: "No web search",
    detail:
      "No web search is set up, so research reads only key-free scholarly and reference sources.",
  };
}
