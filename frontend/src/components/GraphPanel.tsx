import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Maximize, Minimize, Network, RefreshCw } from "lucide-react";
import { backend } from "../api/client";
import type { CodeGraphStatus } from "../api/types";
import { useFocusTrap } from "../hooks/useFocusTrap";
import { useApp } from "../store/app";
import { useCodeGraphLive } from "../store/codeGraphLive";
import { composeDraft } from "../store/composer";
import { useSession } from "../store/session";
import type { GraphHighlight } from "./graph/CodeGraphMap";
import { GraphOverview } from "./graph/GraphInsights";
import { handleTabKeyDown } from "./tabKeyboard";

// Sigma, graphology and the layout code land in their own chunk: only a coding
// session that opens the map needs them, and the entry bundle is held to
// 500 KiB by `scripts/check-bundle-size.mjs`.
const CodeGraphMap = lazy(() =>
  import("./graph/CodeGraphMap").then((module) => ({ default: module.CodeGraphMap })),
);

type GraphTab = "map" | "overview";

const BUILD_POLL_MS = 1_500;
/** Above this many files the map opens on areas rather than every file. */
const AREAS_FIRST_FILES = 400;

const TAB_LABELS: Record<GraphTab, string> = {
  map: "Map",
  overview: "Overview",
};

function builtAgo(seconds: number | null | undefined): string {
  if (!seconds) return "";
  return new Date(seconds * 1_000).toLocaleString();
}

/**
 * The workspace code graph (ADR-029).
 *
 * The graph is parsed locally with tree-sitter into the app's data folder and
 * kept current by a file watcher; this panel shows its state, the map, and an
 * overview for a first read, in the side panel or over the whole window. Nothing here runs a model
 * or touches the repository.
 */
export function GraphPanel({
  workspaceId,
  onOpenFile,
}: {
  workspaceId: string;
  onOpenFile?: (path: string, line: number | null) => void;
}) {
  const [tab, setTab] = useState<GraphTab>("map");
  const expanded = useCodeGraphLive((state) => state.expanded);
  const setExpanded = useCodeGraphLive((state) => state.setExpanded);
  const panelRef = useRef<HTMLDivElement | null>(null);
  const collapse = useCallback(() => setExpanded(false), [setExpanded]);
  useFocusTrap(panelRef, expanded, collapse);
  // The files this conversation changed, newest checkpoint per path.
  const artifacts = useSession((state) => state.artifacts);
  const changedFiles = useMemo(
    () => [
      ...new Set(
        artifacts
          .filter((item) => item.kind === "file_checkpoint")
          .map((item) => String(item.metadata.path ?? item.title).replace(/\\/g, "/")),
      ),
    ],
    [artifacts],
  );
  const openFile = useMemo(
    () =>
      onOpenFile
        ? (path: string, line: number | null) => {
            // The editor lives in the side panel: step out of the full window first.
            setExpanded(false);
            onOpenFile(path, line);
          }
        : undefined,
    [onOpenFile, setExpanded],
  );
  const ask = useCallback(
    (text: string) => {
      setExpanded(false);
      // Below 1100px the panel is a sheet over the composer: step out of it.
      if (window.matchMedia?.("(max-width: 1100px)").matches) {
        useApp.getState().setArtifactOpen(false);
      }
      composeDraft(text);
    },
    [setExpanded],
  );
  const [status, setStatus] = useState<CodeGraphStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [highlight, setHighlight] = useState<GraphHighlight | null>(null);
  const liveState = useCodeGraphLive((state) => state.state);
  const liveProgress = useCodeGraphLive((state) => state.progress);
  const version = useCodeGraphLive((state) => state.version);
  const requestFocus = useCodeGraphLive((state) => state.requestFocus);

  const refresh = useCallback(async () => {
    try {
      const next = await backend.codeGraphStatus(workspaceId);
      setStatus(next);
      setStatusError(null);
      return next;
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : String(error));
      return null;
    }
  }, [workspaceId]);

  // Ask again whenever the session reports a change of state.
  useEffect(() => {
    void refresh();
  }, [refresh, liveState]);

  // And after edits: the counts and the overview are the graph's as it is now.
  // The agent writes files in bursts, so once they pause, like the map.
  const askedAt = useRef(version);
  useEffect(() => {
    if (askedAt.current === version) return;
    const timer = window.setTimeout(() => {
      askedAt.current = version;
      void refresh();
    }, 800);
    return () => window.clearTimeout(timer);
  }, [version, refresh]);

  const building = status?.state === "building" || status?.state === "idle";
  useEffect(() => {
    if (!building) return;
    const timer = window.setInterval(() => void refresh(), BUILD_POLL_MS);
    return () => window.clearInterval(timer);
  }, [building, refresh]);

  const rebuild = async () => {
    setStatusError(null);
    try {
      setStatus(await backend.rebuildCodeGraph(workspaceId));
    } catch (error) {
      setStatusError(error instanceof Error ? error.message : String(error));
    }
  };

  const focusOnMap = (target: string) => {
    requestFocus(target);
    setTab("map");
  };

  if (status === null && statusError === null) {
    return (
      <div className="graph-panel" ref={panelRef}>
        <div className="graph-panel-loading">
          <Loader2 className="spin" size={16} aria-hidden /> Loading the code graph…
        </div>
      </div>
    );
  }

  const progress = building ? (liveProgress ?? status?.progress) : null;
  const ready = status?.state === "ready";

  return (
    <div
      ref={panelRef}
      className={`graph-panel${expanded ? " graph-panel-expanded" : ""}`}
      role={expanded ? "dialog" : undefined}
      aria-modal={expanded || undefined}
      aria-label={expanded ? "Code map" : undefined}
      tabIndex={expanded ? -1 : undefined}
    >
      <div className="graph-panel-header">
        <Network size={16} aria-hidden />
        <h3>{expanded ? "Code map" : "Code graph"}</h3>
        {ready && (
          <div className="graph-view-tabs" role="tablist" aria-label="Graph views">
            {(Object.keys(TAB_LABELS) as GraphTab[]).map((item) => (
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
                {TAB_LABELS[item]}
              </button>
            ))}
          </div>
        )}
        <span
          className="graph-panel-state"
          role="status"
          title={
            ready
              ? `${(status?.files ?? 0).toLocaleString()} files · ${(status?.symbols ?? 0).toLocaleString()} symbols · ${(status?.edges ?? 0).toLocaleString()} links`
              : undefined
          }
        >
          {ready
            ? `${(status?.files ?? 0).toLocaleString()} files · ${(status?.symbols ?? 0).toLocaleString()} symbols · ${(status?.edges ?? 0).toLocaleString()} links`
            : status?.state === "error"
              ? "Build failed"
              : status
                ? "Building…"
                : "Unavailable"}
        </span>
        <button
          type="button"
          className="graph-refresh"
          onClick={() => void rebuild()}
          disabled={building}
          aria-label="Rebuild the code graph"
          title={ready && status?.built_at ? `Built ${builtAgo(status.built_at)}` : undefined}
        >
          <RefreshCw size={13} aria-hidden />
        </button>
        <button
          type="button"
          className="graph-refresh graph-expand"
          onClick={() => setExpanded(!expanded)}
          aria-label={expanded ? "Back to the side panel" : "Show the map over the whole window"}
          aria-pressed={expanded}
          title={expanded ? "Back to the side panel (Esc)" : "Full window"}
        >
          {expanded ? <Minimize size={13} aria-hidden /> : <Maximize size={13} aria-hidden />}
        </button>
      </div>

      {statusError && <p className="graph-panel-error">{statusError}</p>}
      {status?.state === "error" && status.error && (
        <p className="graph-panel-error">The last build failed: {status.error}</p>
      )}

      {building && (
        <div className="graph-progress">
          <p className="graph-panel-hint">
            Indexing this workspace locally. Nothing leaves this machine, and the index lives in the
            app&apos;s data folder, not in the repository.
          </p>
          {progress && progress.total > 0 && (
            <progress
              max={progress.total}
              value={progress.done}
              aria-label={`Parsed ${progress.done} of ${progress.total} files`}
            />
          )}
        </div>
      )}

      {ready && (
        <>
          {/* The map stays mounted behind the overview so its layout and
              camera survive a look at it. */}
          <div
            role="tabpanel"
            id="graph-panel-map"
            aria-labelledby="graph-tab-map"
            hidden={tab !== "map"}
            className="graph-tabpanel"
          >
            <Suspense
              fallback={
                <div className="graph-map-loading">
                  <Loader2 className="spin" size={16} aria-hidden /> Loading the map…
                </div>
              }
            >
              <CodeGraphMap
                workspaceId={workspaceId}
                initialLevel={(status?.files ?? 0) > AREAS_FIRST_FILES ? "clusters" : "files"}
                onOpenFile={openFile}
                highlight={highlight}
                onHighlightShown={() => setHighlight(null)}
                changedFiles={changedFiles}
                onAsk={ask}
              />
            </Suspense>
          </div>
          {tab === "overview" && (
            <div
              role="tabpanel"
              id="graph-panel-overview"
              aria-labelledby="graph-tab-overview"
              className="graph-tabpanel"
            >
              <GraphOverview
                workspaceId={workspaceId}
                version={status?.version ?? version}
                onFocus={focusOnMap}
                onShowCycle={(paths) => {
                  setHighlight({
                    kind: "cycle",
                    paths,
                    label: `Import cycle across ${paths.length} files`,
                  });
                  setTab("map");
                }}
              />
            </div>
          )}
        </>
      )}
    </div>
  );
}
