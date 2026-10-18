import { useEffect, useState } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";
import { backend } from "../../api/client";
import type { CodeGraphInsights, CodeGraphOverview } from "../../api/types";

/**
 * What the code graph says about the repository as a whole: entry points,
 * hubs, import cycles, unreferenced symbols and its main areas -- all computed
 * locally from the index, with no model involved.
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

export function GraphInsights({
  workspaceId,
  version,
  onFocus,
  onShowCycle,
  onOpenFile,
}: {
  workspaceId: string;
  /** Changes when the graph does, so the insights are recomputed. */
  version: number;
  onFocus: (target: string) => void;
  onShowCycle: (paths: string[]) => void;
  onOpenFile?: (path: string, line: number | null) => void;
}) {
  const { value, error } = useLoad<CodeGraphInsights>(loadInsights, workspaceId, version);
  if (error) return <p className="graph-panel-error">{error}</p>;
  if (!value) return <Loading what="insights" />;
  const topRank = Math.max(1e-9, ...value.hubs.map((hub) => hub.rank ?? 0));
  return (
    <div className="cg-insights">
      <section>
        <h4>Import cycles ({value.cycles.length})</h4>
        {value.cycles.length === 0 ? (
          <p className="cg-note">No files import each other in a loop.</p>
        ) : (
          <ul className="cg-insight-list">
            {value.cycles.slice(0, 20).map((cycle) => (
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
      <section>
        <h4>Hubs</h4>
        <p className="cg-note">
          The files the rest of the code leans on most, ranked by how much depends on them.
        </p>
        <ul className="cg-insight-list cg-hotspots">
          {value.hubs.map((hub) => (
            <li key={hub.id}>
              <FileButton path={hub.path ?? hub.id} onFocus={onFocus} />
              <span className="cg-bar" aria-hidden>
                <span style={{ width: `${Math.max(4, ((hub.rank ?? 0) / topRank) * 100)}%` }} />
              </span>
              <span className="cg-node-meta">{hub.degree ?? 0} links</span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h4>Hotspots</h4>
        <p className="cg-note">
          Files that change most and are largest: where bugs and reviews tend to cluster (from the
          last 1,000 commits).
        </p>
        {value.hotspots.length === 0 ? (
          <p className="cg-note">There is no git history to rank by.</p>
        ) : (
          <ul className="cg-insight-list cg-hotspots">
            {value.hotspots.map((spot) => (
              <li key={spot.path}>
                <FileButton path={spot.path} onFocus={onFocus} />
                <span className="cg-bar" aria-hidden>
                  <span style={{ width: `${Math.max(4, spot.score * 100)}%` }} />
                </span>
                <span className="cg-node-meta">
                  {spot.churn} commits · {spot.loc.toLocaleString()} lines
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h4>Entry points</h4>
        {value.entry_points.length === 0 ? (
          <p className="cg-note">Nothing stands out as an entry point.</p>
        ) : (
          <ul className="cg-insight-list">
            {value.entry_points.map((path) => (
              <li key={path}>
                <FileButton path={path} onFocus={onFocus} />
              </li>
            ))}
          </ul>
        )}
      </section>
      <section>
        <h4>Areas ({value.communities.length})</h4>
        <ul className="cg-insight-list">
          {value.communities.map((area) => (
            <li key={area.id}>
              <button type="button" className="cg-link" onClick={() => onFocus(area.id)}>
                {area.name}
              </button>
              <span className="cg-node-meta">{area.size} files</span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h4>Unreferenced ({value.orphans.length})</h4>
        <p className="cg-note">
          Functions and classes nothing in the indexed code calls. Some are entry points, callbacks
          or used dynamically; others may be dead code.
        </p>
        <ul className="cg-insight-list">
          {value.orphans.map((orphan) => (
            <li key={orphan.id}>
              {onOpenFile && orphan.path ? (
                <button
                  type="button"
                  className="cg-link"
                  onClick={() => onOpenFile(orphan.path!, orphan.line ?? null)}
                >
                  {orphan.qualname ?? orphan.label}
                </button>
              ) : (
                <span>{orphan.qualname ?? orphan.label}</span>
              )}
              <span className="cg-node-meta">{orphan.path}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

export function GraphOverviewPanel({
  workspaceId,
  version,
  onFocus,
}: {
  workspaceId: string;
  version: number;
  onFocus: (target: string) => void;
}) {
  const { value, error } = useLoad<CodeGraphOverview>(loadOverview, workspaceId, version);
  if (error) return <p className="graph-panel-error">{error}</p>;
  if (!value) return <Loading what="the overview" />;
  const languages = Object.entries(value.languages);
  const total = languages.reduce((sum, [, count]) => sum + count, 0) || 1;
  return (
    <div className="cg-insights">
      <p className="cg-note">Computed locally from the code graph; no model was used.</p>
      <section>
        <h4>Languages</h4>
        <ul className="cg-bars">
          {languages.map(([language, count]) => (
            <li key={language}>
              <span className="cg-bar-label">{language}</span>
              <span className="cg-bar" aria-hidden>
                <span style={{ width: `${Math.max(2, (count / total) * 100)}%` }} />
              </span>
              <span className="cg-node-meta">{count} files</span>
            </li>
          ))}
        </ul>
      </section>
      <section>
        <h4>Main areas</h4>
        <ul className="cg-insight-list">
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
        <h4>Where to start reading</h4>
        <ul className="cg-insight-list">
          {[...value.entry_points, ...value.hubs]
            .filter((path, index, all): path is string => !!path && all.indexOf(path) === index)
            .slice(0, 12)
            .map((path) => (
              <li key={path}>
                <FileButton path={path} onFocus={onFocus} />
              </li>
            ))}
        </ul>
      </section>
      {value.external_packages.length > 0 && (
        <section>
          <h4>External packages</h4>
          <p className="cg-packages">{value.external_packages.join(", ")}</p>
        </section>
      )}
      <p className="cg-note">
        {value.cycles === 0
          ? "No import cycles."
          : `${value.cycles} import cycle${value.cycles === 1 ? "" : "s"} — see Insights.`}
      </p>
    </div>
  );
}
