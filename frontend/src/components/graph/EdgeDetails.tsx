import { useEffect, useRef, useState } from "react";
import { ArrowRight, ExternalLink, Loader2, X } from "lucide-react";
import { backend } from "../../api/client";
import type { CodeGraphEdgeDetails, GraphNodeRef } from "../../api/types";

/**
 * Why one thing on the map connects to another: what is imported (by name),
 * which functions call which, which classes inherit, and the lines where each
 * happens -- every line opens the editor there.
 */

const KIND_LABEL: Record<string, string> = {
  imports: "imports",
  calls: "calls",
  extends: "extends",
  implements: "implements",
  tests: "tests",
};

function nameOf(node: Pick<GraphNodeRef, "id" | "qualname" | "label" | "path">): string {
  return node.qualname ?? node.label ?? node.path ?? node.id;
}

export function EdgeDetails({
  workspaceId,
  source,
  target,
  sourceLabel,
  targetLabel,
  refreshKey = 0,
  onClose,
  onOpen,
  onJump,
}: {
  workspaceId: string;
  source: string;
  target: string;
  /** What the map calls each end, until the details arrive. */
  sourceLabel: string;
  targetLabel: string;
  /** Changes when the code did: the lines may have moved. */
  refreshKey?: number;
  onClose: () => void;
  onOpen?: (path: string, line: number | null) => void;
  onJump: (node: GraphNodeRef) => void;
}) {
  const [details, setDetails] = useState<CodeGraphEdgeDetails | null>(null);
  const [error, setError] = useState<string | null>(null);
  const regionRef = useRef<HTMLDivElement | null>(null);

  // Opened from a button in the details it replaces: take the focus that
  // button had, so the keyboard is not left on the page body.
  useEffect(() => {
    regionRef.current?.focus();
  }, [source, target]);

  // Another connection starts empty; the same one again is read in place.
  useEffect(() => setDetails(null), [workspaceId, source, target]);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    backend
      .codeGraphEdge(workspaceId, source, target)
      .then((found) => {
        if (!cancelled) setDetails(found);
      })
      .catch((cause: unknown) => {
        if (cancelled) return;
        // Not what it was: one end may be gone from the code.
        setDetails(null);
        setError(cause instanceof Error ? cause.message : String(cause));
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, source, target, refreshKey]);

  const title = details
    ? `${nameOf(details.source)} → ${nameOf(details.target)}`
    : `${sourceLabel} → ${targetLabel}`;
  const open = (path: string, line: number | null) => onOpen?.(path, line);

  return (
    <div
      ref={regionRef}
      className="cg-details cg-edge"
      role="region"
      aria-label={`How ${title} connect`}
      tabIndex={-1}
    >
      <div className="cg-details-head">
        <strong>{title}</strong>
        <button type="button" onClick={onClose} aria-label="Close connection details">
          <X size={12} aria-hidden />
        </button>
      </div>
      {error && <p className="graph-panel-error">{error}</p>}
      {!details && !error && (
        <p className="cg-note" role="status">
          <Loader2 className="spin" size={12} aria-hidden /> Finding how they connect…
        </p>
      )}
      {details && (
        <>
          {details.total === 0 ? (
            <p className="cg-note">
              Nothing in the first one uses the second directly. The link may run the other way, or
              through code the graph could not resolve.
            </p>
          ) : (
            <p className="cg-edge-kinds">
              {details.kinds.map((kind) => (
                <span key={kind} className={`cg-chip cg-chip-${kind}`}>
                  {KIND_LABEL[kind] ?? kind}
                </span>
              ))}
              <span className="cg-node-meta">
                {details.total.toLocaleString()} relationship{details.total === 1 ? "" : "s"}
              </span>
            </p>
          )}
          {details.imports.length > 0 && (
            <section className="cg-refs">
              <h5>Imports</h5>
              <ul>
                {details.imports.map((item) => (
                  <li key={`${item.source}>${item.target}`} className="cg-edge-import">
                    <span>
                      <code>{item.source}</code> imports{" "}
                      {item.names.length ? <strong>{item.names.join(", ")}</strong> : "the module"}{" "}
                      from <code>{item.target}</code>
                    </span>
                    {onOpen && item.lines.length > 0 && (
                      <button type="button" onClick={() => open(item.source, item.lines[0])}>
                        line {item.lines[0]}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          )}
          {details.pairs.length > 0 && (
            <section className="cg-refs">
              <h5>Calls and inheritance</h5>
              <ul>
                {details.pairs.map((pair) => (
                  <li key={`${pair.source.id}>${pair.target.id}`} className="cg-edge-pair">
                    <button type="button" onClick={() => onJump(pair.source)}>
                      {nameOf(pair.source)}
                    </button>
                    <span className="cg-edge-verb">
                      <ArrowRight size={11} aria-hidden /> {KIND_LABEL[pair.kind] ?? pair.kind}
                    </span>
                    <button type="button" onClick={() => onJump(pair.target)}>
                      {nameOf(pair.target)}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {details.occurrences.length > 0 && (
            <section className="cg-refs">
              <h5>Where</h5>
              <ul className="cg-occurrences">
                {details.occurrences.map((item) => (
                  <li key={`${item.path}:${item.line}`}>
                    <button
                      type="button"
                      onClick={() => open(item.path, item.line)}
                      disabled={!onOpen}
                      title={onOpen ? "Open in the editor" : undefined}
                    >
                      <span className="cg-node-meta">
                        {item.path}:{item.line}
                      </span>
                      {item.text && <code>{item.text}</code>}
                      {onOpen && <ExternalLink size={11} aria-hidden />}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {details.files.length > 0 &&
            (details.source.kind === "directory" || details.source.kind === "community") && (
              <section className="cg-refs">
                <h5>Files involved</h5>
                <ul>
                  {details.files.map((pair) => (
                    <li key={`${pair.source}>${pair.target}`} className="cg-edge-import">
                      <span>
                        <code>{pair.source}</code> → <code>{pair.target}</code>
                      </span>
                      <span className="cg-node-meta">×{pair.weight}</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
        </>
      )}
    </div>
  );
}
