import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { Hammer, Loader2, Network, RefreshCw } from "lucide-react";
import { backend } from "../api/client";
import type { GraphQueryInput, GraphStatus } from "../api/types";
import { handleTabKeyDown } from "./tabKeyboard";

// Lazily loaded so the layout engine and canvas renderer land in their own
// chunk: they are only needed by a coding session that opens the map, and the
// entry bundle is held to 500 KiB by `scripts/check-bundle-size.mjs`.
const GraphView = lazy(() =>
  import("./graph/GraphView").then((module) => ({ default: module.GraphView })),
);
const CodebaseOverview = lazy(() =>
  import("./graph/CodebaseOverview").then((module) => ({ default: module.CodebaseOverview })),
);

type GraphTab = "map" | "overview" | "query";

const BUILD_POLL_MS = 2_500;

function formatBytes(size: number | null): string {
  if (size === null) return "—";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Code knowledge-graph panel for a coding workspace.
 *
 * Three views over one graph: **Map** draws it, **Overview** shows what
 * graphify wrote about the repository, and **Query** is the original textual
 * interface, unchanged, mirroring the agent's `code_graph` tool.
 *
 * graphify's own `graph.html` is still intentionally NOT embedded — the CSP is
 * `default-src 'self'` and workspace files are not served. The Map instead
 * fetches the graph as JSON from this app's own API and draws it with this
 * app's own code, which needs no CSP exception at all.
 */
export function GraphPanel({
  workspaceId,
  onOpenFile,
}: {
  workspaceId: string;
  onOpenFile?: (path: string, line: number | null) => void;
}) {
  const [tab, setTab] = useState<GraphTab>("map");
  const [status, setStatus] = useState<GraphStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [building, setBuilding] = useState(false);
  const [action, setAction] = useState<GraphQueryInput["action"]>("query");
  const [query, setQuery] = useState("");
  const [source, setSource] = useState("");
  const [target, setTarget] = useState("");
  const [output, setOutput] = useState<string | null>(null);
  const [queryError, setQueryError] = useState<string | null>(null);
  const [querying, setQuerying] = useState(false);
  const pollRef = useRef<number | null>(null);

  const refresh = useCallback(async () => {
    try {
      const next = await backend.graphStatus(workspaceId);
      setStatus(next);
      setStatusError(null);
      return next;
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : String(error));
      return null;
    }
  }, [workspaceId]);

  useEffect(() => {
    void refresh();
    return () => {
      if (pollRef.current !== null) window.clearInterval(pollRef.current);
    };
  }, [refresh]);

  useEffect(() => {
    const shouldPoll = building || status?.building;
    if (shouldPoll && pollRef.current === null) {
      pollRef.current = window.setInterval(async () => {
        const next = await refresh();
        if (next && !next.building) {
          setBuilding(false);
          if (pollRef.current !== null) {
            window.clearInterval(pollRef.current);
            pollRef.current = null;
          }
        }
      }, BUILD_POLL_MS);
    }
    if (!shouldPoll && pollRef.current !== null) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, [building, status?.building, refresh]);

  const startBuild = async () => {
    setStatusError(null);
    try {
      const response = await backend.buildGraph(workspaceId);
      setStatus(response.status);
      setBuilding(true);
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : String(error));
    }
  };

  const runQuery = async () => {
    // god-nodes takes no caller text at all -- it is "show me the hubs", and
    // demanding a query for it would make the one orientation action the panel
    // offers impossible to run.
    const value: GraphQueryInput =
      action === "god-nodes"
        ? { action, top: 20 }
        : action === "path"
          ? { action, source: source.trim(), target: target.trim() }
          : { action, query: query.trim() };
    if (action === "path" && (!value.source || !value.target)) return;
    if (action !== "path" && action !== "god-nodes" && !value.query) return;
    setQuerying(true);
    setQueryError(null);
    try {
      const response = await backend.queryGraph(workspaceId, value);
      setOutput(response.output);
    } catch (error) {
      setOutput(null);
      setQueryError(error instanceof Error ? error.message : String(error));
    } finally {
      setQuerying(false);
    }
  };

  if (status === null && statusError === null) {
    return (
      <div className="graph-panel">
        <div className="graph-panel-loading">
          <Loader2 className="spin" size={16} aria-hidden /> Loading graph status…
        </div>
      </div>
    );
  }

  const busy = building || Boolean(status?.building);

  return (
    <div className="graph-panel">
      <div className="graph-panel-header">
        <Network size={16} aria-hidden />
        <h3>Code knowledge graph</h3>
        <button
          type="button"
          className="graph-refresh"
          onClick={() => void refresh()}
          aria-label="Refresh graph status"
        >
          <RefreshCw size={13} aria-hidden />
        </button>
      </div>

      {statusError && <p className="graph-panel-error">{statusError}</p>}

      {status && !status.available && (
        <p className="graph-panel-hint">
          The graphify CLI was not found. Install it with <code>pip install graphifyy</code> or set
          its path in Settings &gt; Code graph.
        </p>
      )}
      {status && status.available && !status.enabled && (
        <p className="graph-panel-hint">
          The code graph integration is disabled — enable it in Settings &gt; Code graph.
        </p>
      )}

      {status && (
        <dl className="graph-stats">
          <div>
            <dt>Status</dt>
            <dd>{busy ? "Building…" : status.built ? "Ready" : "Not built"}</dd>
          </div>
          <div>
            <dt>Nodes</dt>
            <dd>{status.node_count ?? "—"}</dd>
          </div>
          <div>
            <dt>Edges</dt>
            <dd>{status.edge_count ?? "—"}</dd>
          </div>
          <div>
            <dt>Size</dt>
            <dd>{formatBytes(status.graph_bytes)}</dd>
          </div>
          <div>
            <dt>Built</dt>
            <dd>{status.built_at ? new Date(status.built_at).toLocaleString() : "—"}</dd>
          </div>
        </dl>
      )}

      {status?.last_error && <p className="graph-panel-error">Last error: {status.last_error}</p>}

      {status && status.available && status.enabled && (
        <div className="graph-actions">
          <button type="button" onClick={() => void startBuild()} disabled={busy}>
            {busy ? (
              <>
                <Loader2 className="spin" size={13} aria-hidden /> Building…
              </>
            ) : (
              <>
                <Hammer size={13} aria-hidden /> {status.built ? "Rebuild graph" : "Build graph"}
              </>
            )}
          </button>
          <span className="graph-actions-hint">
            Add <code>graphify-out/</code> to this repository&apos;s .gitignore.
          </span>
        </div>
      )}

      {status && status.built && (
        <>
          <div className="graph-view-tabs" role="tablist" aria-label="Graph views">
            {(["map", "overview", "query"] as GraphTab[]).map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                id={`graph-tab-${item}`}
                aria-selected={tab === item}
                aria-controls={`graph-panel-${item}`}
                tabIndex={tab === item ? 0 : -1}
                className={tab === item ? "active" : undefined}
                onClick={() => setTab(item)}
                onKeyDown={handleTabKeyDown}
              >
                {item === "map" ? "Map" : item === "overview" ? "Overview" : "Query"}
              </button>
            ))}
          </div>

          {tab === "map" && (
            <div role="tabpanel" id="graph-panel-map" aria-labelledby="graph-tab-map">
              <Suspense
                fallback={
                  <div className="graph-map-loading">
                    <Loader2 className="spin" size={16} aria-hidden /> Loading the map…
                  </div>
                }
              >
                <GraphView
                  workspaceId={workspaceId}
                  onOpenFile={onOpenFile}
                  onExplain={(nodeId) => {
                    // Hand the node straight to the textual view rather than
                    // rendering a second explanation surface inside the map.
                    // The id, not the label: a shared label makes graphify
                    // refuse as ambiguous, and its answer names the node anyway.
                    setTab("query");
                    setAction("explain");
                    setQuery(nodeId);
                  }}
                />
              </Suspense>
            </div>
          )}

          {tab === "overview" && (
            <div role="tabpanel" id="graph-panel-overview" aria-labelledby="graph-tab-overview">
              <Suspense
                fallback={
                  <div className="graph-map-loading">
                    <Loader2 className="spin" size={16} aria-hidden /> Loading the overview…
                  </div>
                }
              >
                <CodebaseOverview workspaceId={workspaceId} />
              </Suspense>
            </div>
          )}

          <div
            className="graph-query"
            role="tabpanel"
            id="graph-panel-query"
            aria-labelledby="graph-tab-query"
            hidden={tab !== "query"}
          >
            <div className="graph-query-controls">
              <select
                value={action}
                onChange={(event) => setAction(event.target.value as GraphQueryInput["action"])}
                aria-label="Graph action"
              >
                <option value="query">query</option>
                <option value="explain">explain</option>
                <option value="affected">affected</option>
                <option value="path">path</option>
                <option value="god-nodes">god-nodes</option>
              </select>
              {action === "god-nodes" ? null : action === "path" ? (
                <>
                  <input
                    value={source}
                    onChange={(event) => setSource(event.target.value)}
                    placeholder="Source node"
                    aria-label="Source node"
                  />
                  <input
                    value={target}
                    onChange={(event) => setTarget(event.target.value)}
                    placeholder="Target node"
                    aria-label="Target node"
                  />
                </>
              ) : (
                <input
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") void runQuery();
                  }}
                  placeholder={action === "query" ? "Ask about the codebase…" : "Node name…"}
                  aria-label="Graph query"
                />
              )}
              <button type="button" onClick={() => void runQuery()} disabled={querying}>
                {querying ? <Loader2 className="spin" size={13} aria-hidden /> : "Run"}
              </button>
            </div>
            {queryError && <p className="graph-panel-error">{queryError}</p>}
            {output !== null && <pre className="graph-output">{output}</pre>}
          </div>
        </>
      )}
    </div>
  );
}
