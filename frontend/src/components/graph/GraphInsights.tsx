import { useEffect, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { backend } from "../../api/client";
import type { CodeGraphInsights, CodeGraphOverview } from "../../api/types";

/**
 * The repository at a glance, for someone reading it for the first time:
 * where to start, its main areas, the files the rest leans on, what it
 * depends on, and any import cycles -- all computed locally from the index,
 * with no model involved.
 *
 * This was two tabs, Insights and Overview, that repeated each other and
 * added hotspots (from git churn) and "unreferenced" symbols, which in a
 * dynamic language are mostly entry points and callbacks rather than dead
 * code. Both went: neither helped anyone understand the code.
 */

/** Loads `fetcher(workspaceId)` again whenever the graph's version changes. */
function useLoad<T>(
  fetcher: (workspaceId: string) => Promise<T>,
  workspaceId: string,
  version: number,
) {
  const [value, setValue] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    setError(null);
    fetcher(workspaceId)
      .then((next) => {
        if (!cancelled) setValue(next);
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [fetcher, workspaceId, version]);
  return { value, error };
}

const loadInsights = (workspaceId: string) => backend.codeGraphInsights(workspaceId);
const loadOverview = (workspaceId: string) => backend.codeGraphOverview(workspaceId);

function Loading({ what }: { what: string }) {
  return (
    <div className="graph-map-loading">
      <Loader2 className="spin" size={16} aria-hidden /> Loading {what}…
    </div>
  );
}

function FileButton({ path, onFocus }: { path: string; onFocus: (path: string) => void }) {
  return (
    <button type="button" className="cg-link" onClick={() => onFocus(path)}>
      {path}
    </button>
  );
}

export function GraphOverview({
  workspaceId,
  version,
  onFocus,
  onShowCycle,
}: {
  workspaceId: string;
  /** Changes when the graph does, so the overview is recomputed. */
  version: number;
  onFocus: (target: string) => void;
  onShowCycle: (paths: string[]) => void;
}) {
  const overview = useLoad<CodeGraphOverview>(loadOverview, workspaceId, version);
  const insights = useLoad<CodeGraphInsights>(loadInsights, workspaceId, version);
  const error = overview.error ?? insights.error;
  if (error) return <p className="graph-panel-error">{error}</p>;
  if (!overview.value) return <Loading what="the overview" />;
  const value = overview.value;
  const languages = Object.entries(value.languages).sort((a, b) => b[1] - a[1]);
  const hubs = insights.value?.hubs ?? [];
  const topRank = Math.max(1e-9, ...hubs.map((hub) => hub.rank ?? 0));
  const cycles = insights.value?.cycles ?? [];
  const reading = [...value.entry_points, ...value.hubs]
    .filter((path, index, all): path is string => !!path && all.indexOf(path) === index)
    .slice(0, 12);

  return (
    <div className="cg-insights">
      <p className="cg-note">
        {languages.length > 0 &&
          `${languages.map(([language, count]) => `${language} ${count}`).join(" · ")} files. `}
        Computed locally from the code graph; no model was used.
      </p>
      <section>
        <h4>Where to start reading</h4>
        {reading.length === 0 ? (
          <p className="cg-note">Nothing stands out as an entry point.</p>
        ) : (
          <ul className="cg-insight-list">
            {reading.map((path) => (
              <li key={path}>
                <FileButton path={path} onFocus={onFocus} />
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h4>Main areas</h4>
        <ul className="cg-insight-list cg-area-list">
          {value.areas.map((area) => (
            <li key={area.id}>
              <button type="button" className="cg-link" onClick={() => onFocus(area.id)}>
                {area.name}
              </button>
              <span className="cg-node-meta">
                {area.size} files · e.g. {area.sample.slice(0, 2).join(", ")}
              </span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h4>Most-used files</h4>
        <p className="cg-note">The files the rest of the code leans on most.</p>
        {!insights.value ? (
          <Loading what="the most-used files" />
        ) : (
          <ul className="cg-insight-list cg-hubs">
            {hubs.map((hub) => (
              <li key={hub.id}>
                <FileButton path={hub.path ?? hub.id} onFocus={onFocus} />
                <span className="cg-bar" aria-hidden>
                  <span style={{ width: `${Math.max(4, ((hub.rank ?? 0) / topRank) * 100)}%` }} />
                </span>
                <span className="cg-node-meta">{hub.degree ?? 0} links</span>
              </li>
            ))}
          </ul>
        )}
      </section>
      {value.external_packages.length > 0 && (
        <section>
          <h4>Dependencies</h4>
          <p className="cg-packages">{value.external_packages.join(", ")}</p>
        </section>
      )}
      <section>
        <h4>Import cycles{insights.value ? ` (${cycles.length})` : ""}</h4>
        {!insights.value ? null : cycles.length === 0 ? (
          <p className="cg-note">No files import each other in a loop.</p>
        ) : (
          <ul className="cg-insight-list">
            {cycles.slice(0, 20).map((cycle) => (
              <li key={cycle.join("|")}>
                <AlertTriangle size={12} aria-hidden className="cg-warn" />
                <span className="cg-cycle">{cycle.join(" ⇄ ")}</span>
                <button type="button" onClick={() => onShowCycle(cycle)}>
                  Show on map
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
