import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import { backend } from "../../api/client";
import type { GraphNodeRef } from "../../api/types";

/**
 * Who calls a function, and who calls them -- or what it calls, and what those
 * call -- as a tree that opens one level at a time. Each level is one node
 * details request; a function already on the branch is marked rather than
 * opened again, so recursion cannot run away.
 */

export type CallDirection = "incoming" | "outgoing";

/** Levels below the root a branch may open. */
export const MAX_CALL_DEPTH = 5;

function nameOf(node: GraphNodeRef): string {
  return node.qualname ?? node.label ?? node.id;
}

export function CallHierarchy({
  workspaceId,
  root,
  refreshKey = 0,
  onJump,
}: {
  workspaceId: string;
  root: string;
  /** Changes when the code did: who calls what may have changed with it. */
  refreshKey?: number;
  onJump: (node: GraphNodeRef) => void;
}) {
  const [direction, setDirection] = useState<CallDirection>("incoming");
  const [children, setChildren] = useState<Record<string, GraphNodeRef[]>>({});
  const [open, setOpen] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState<Set<string>>(new Set());
  const [error, setError] = useState<string | null>(null);
  const requested = useRef(new Set<string>());

  const load = useCallback(
    (id: string) => {
      const key = `${direction}:${id}`;
      if (requested.current.has(key)) return;
      requested.current.add(key);
      setLoading((current) => new Set(current).add(key));
      backend
        .codeGraphNode(workspaceId, id)
        .then((details) => {
          setChildren((current) => ({
            ...current,
            [key]: direction === "incoming" ? details.callers : details.callees,
          }));
        })
        .catch((cause: unknown) => {
          requested.current.delete(key);
          setError(cause instanceof Error ? cause.message : String(cause));
        })
        .finally(() =>
          setLoading((current) => {
            const next = new Set(current);
            next.delete(key);
            return next;
          }),
        );
    },
    [direction, workspaceId],
  );

  // A new root or direction starts a fresh tree.
  useEffect(() => {
    requested.current = new Set();
    setChildren({});
    setOpen(new Set());
    setError(null);
  }, [root, direction, workspaceId]);

  useEffect(() => {
    load(root);
  }, [load, root]);

  // The code changed: read every level on screen again. Each keeps what it
  // shows until its answer is here, and the branches opened stay open.
  const readAt = useRef(refreshKey);
  useEffect(() => {
    if (readAt.current === refreshKey) return;
    readAt.current = refreshKey;
    const levels = [...requested.current].map((key) => key.slice(key.indexOf(":") + 1));
    requested.current = new Set();
    setError(null);
    for (const id of levels) load(id);
  }, [refreshKey, load]);

  const toggle = (branch: string, id: string) => {
    const opening = !open.has(branch);
    setOpen((current) => {
      const next = new Set(current);
      if (opening) next.add(branch);
      else next.delete(branch);
      return next;
    });
    if (opening) load(id);
  };

  const renderLevel = (id: string, trail: string[], depth: number) => {
    const key = `${direction}:${id}`;
    const items = children[key];
    if (loading.has(key) && !items) {
      return (
        <p className="cg-note" role="status">
          <Loader2 className="spin" size={12} aria-hidden /> Loading…
        </p>
      );
    }
    if (!items) return null;
    if (!items.length) {
      return (
        <p className="cg-note">
          {direction === "incoming"
            ? "Nothing in the indexed code calls this."
            : "This calls nothing the graph could resolve."}
        </p>
      );
    }
    return (
      <ul className="cg-tree">
        {items.map((item) => {
          const branch = [...trail, item.id].join(">");
          const recursive = trail.includes(item.id);
          const canOpen = depth < MAX_CALL_DEPTH && !recursive;
          const expanded = open.has(branch);
          return (
            <li key={branch}>
              <span className="cg-tree-row">
                {canOpen ? (
                  <button
                    type="button"
                    className="cg-tree-toggle"
                    aria-expanded={expanded}
                    aria-label={`${expanded ? "Collapse" : "Expand"} ${nameOf(item)}`}
                    onClick={() => toggle(branch, item.id)}
                  >
                    {expanded ? (
                      <ChevronDown size={12} aria-hidden />
                    ) : (
                      <ChevronRight size={12} aria-hidden />
                    )}
                  </button>
                ) : (
                  <span className="cg-tree-spacer" aria-hidden />
                )}
                <button type="button" className="cg-link" onClick={() => onJump(item)}>
                  {nameOf(item)}
                </button>
                {recursive && <span className="cg-node-meta">recursive</span>}
                {item.path && (
                  <span className="cg-node-meta">
                    {item.path}
                    {item.line ? `:${item.line}` : ""}
                  </span>
                )}
              </span>
              {expanded && renderLevel(item.id, [...trail, item.id], depth + 1)}
            </li>
          );
        })}
      </ul>
    );
  };

  return (
    <div className="cg-hierarchy">
      <div className="cg-levels" role="group" aria-label="Call direction">
        <button
          type="button"
          aria-pressed={direction === "incoming"}
          onClick={() => setDirection("incoming")}
        >
          Called by
        </button>
        <button
          type="button"
          aria-pressed={direction === "outgoing"}
          onClick={() => setDirection("outgoing")}
        >
          Calls
        </button>
      </div>
      {error && <p className="graph-panel-error">{error}</p>}
      {renderLevel(root, [root], 0)}
    </div>
  );
}
