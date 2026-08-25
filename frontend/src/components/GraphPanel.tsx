import { useCallback, useEffect, useRef, useState } from "react";
import { Hammer, Loader2, Network, RefreshCw } from "lucide-react";
import { backend } from "../api/client";
import type { GraphQueryInput, GraphStatus } from "../api/types";

const BUILD_POLL_MS = 2_500;

function formatBytes(size: number | null): string {
  if (size === null) return "—";
  if (size < 1024) return `${size} B`;
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`;
  return `${(size / (1024 * 1024)).toFixed(1)} MB`;
}

/**
 * Code knowledge-graph panel for a coding workspace: build status/stats,
 * Build/Rebuild, and an on-demand query box mirroring the agent's code_graph
 * tool. graph.html is intentionally NOT embedded (CSP: default-src 'self',
 * workspace files are not served) — output is textual.
 */
export function GraphPanel({ workspaceId }: { workspaceId: string }) {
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
    const value: GraphQueryInput =
      action === "path"
        ? { action, source: source.trim(), target: target.trim() }
        : { action, query: query.trim() };
    if (action === "path" ? !value.source || !value.target : !value.query) return;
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
          The graphify CLI was not found. Install it with <code>pip install graphifyy</code> or
          set its path in Settings &gt; Code graph.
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
            <dd>
              {busy ? "Building…" : status.built ? "Ready" : "Not built"}
            </dd>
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

      {status?.last_error && (
        <p className="graph-panel-error">Last error: {status.last_error}</p>
      )}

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
        <div className="graph-query">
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
            </select>
            {action === "path" ? (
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
                placeholder={
                  action === "query" ? "Ask about the codebase…" : "Node name…"
                }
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
      )}
    </div>
  );
}
