import { useEffect, useState } from "react";
import { Loader2 } from "lucide-react";
import { backend } from "../../api/client";
import type { GraphOverview } from "../../api/types";
import { MarkdownMessage } from "../MarkdownMessage";
import { handleTabKeyDown } from "../tabKeyboard";

/**
 * "What is this repository?", answered from what graphify already wrote.
 *
 * A build produces `GRAPH_REPORT.md` and a `wiki/` beside `graph.json`, and
 * until now nothing in the app ever showed them — the files sat in the
 * workspace and the user had to know to open them by hand. The hub list comes
 * from `god-nodes`, the most-connected nodes, which is the fastest honest
 * answer to "where do I start reading?".
 *
 * Markdown goes through the same sanitizing renderer as model output. These
 * files are generated from the user's own code, but they are still untrusted
 * input to this renderer: a repository can contain anything.
 */

type Section = "hubs" | "report" | "wiki";

export function CodebaseOverview({ workspaceId }: { workspaceId: string }) {
  const [overview, setOverview] = useState<GraphOverview | null>(null);
  const [hubs, setHubs] = useState<string | null>(null);
  const [hubsError, setHubsError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [section, setSection] = useState<Section>("hubs");

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    setHubsError(null);

    void backend
      .graphOverview(workspaceId)
      .then((next) => {
        if (!cancelled) setOverview(next);
      })
      .catch((cause) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    // The hub list is a separate call because it runs graphify rather than
    // reading a file: it can fail on its own (no binary, no graph) without
    // taking the written documents down with it.
    void backend
      .queryGraph(workspaceId, { action: "god-nodes", top: 20 })
      .then((result) => {
        if (!cancelled) setHubs(result.output);
      })
      .catch((cause) => {
        if (!cancelled)
          setHubsError(cause instanceof Error ? cause.message : String(cause));
      });

    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  if (loading) {
    return (
      <div className="graph-map-loading">
        <Loader2 className="spin" size={16} aria-hidden /> Reading the codebase overview…
      </div>
    );
  }

  const available: Section[] = ["hubs"];
  if (overview?.report) available.push("report");
  if (overview?.wiki) available.push("wiki");
  const active = available.includes(section) ? section : available[0];

  const titles: Record<Section, string> = {
    hubs: "Architectural hubs",
    report: "Graph report",
    wiki: "Wiki",
  };

  return (
    <div className="codebase-overview">
      <div className="artifact-tab-list" role="tablist" aria-label="Codebase overview views">
        {available.map((item) => (
          <button
            key={item}
            type="button"
            role="tab"
            id={`overview-tab-${item}`}
            aria-selected={active === item}
            aria-controls={`overview-panel-${item}`}
            tabIndex={active === item ? 0 : -1}
            className={active === item ? "active" : undefined}
            onClick={() => setSection(item)}
            onKeyDown={handleTabKeyDown}
          >
            {titles[item]}
          </button>
        ))}
      </div>

      {error && <p className="graph-panel-error">{error}</p>}

      {active === "hubs" && (
        <div role="tabpanel" id="overview-panel-hubs" aria-labelledby="overview-tab-hubs">
          <p className="graph-panel-hint">
            The most connected nodes in this repository. They are where the most
            code meets, so they are usually where reading it should start.
          </p>
          {hubsError ? (
            <p className="graph-panel-error">{hubsError}</p>
          ) : hubs === null ? (
            <p className="graph-map-loading">
              <Loader2 className="spin" size={14} aria-hidden /> Finding the hubs…
            </p>
          ) : (
            <pre className="graph-output">{hubs.trim() || "(the graph returned no hubs)"}</pre>
          )}
        </div>
      )}

      {active === "report" && overview?.report && (
        <div
          role="tabpanel"
          id="overview-panel-report"
          aria-labelledby="overview-tab-report"
          className="codebase-overview-prose"
        >
          <MarkdownMessage text={overview.report} />
        </div>
      )}

      {active === "wiki" && overview?.wiki && (
        <div
          role="tabpanel"
          id="overview-panel-wiki"
          aria-labelledby="overview-tab-wiki"
          className="codebase-overview-prose"
        >
          <MarkdownMessage text={overview.wiki} />
        </div>
      )}

      {!overview?.report && !overview?.wiki && (
        <p className="graph-panel-hint">
          This graph has no written report or wiki. graphify writes them during a
          full build; a graph built with <code>--no-viz</code> has neither.
        </p>
      )}
    </div>
  );
}
