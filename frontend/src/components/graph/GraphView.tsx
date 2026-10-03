import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Crosshair, Loader2, Maximize2, ZoomIn, ZoomOut } from "lucide-react";
import { backend } from "../../api/client";
import type { GraphMap, GraphMapNode } from "../../api/types";
import { useMediaQuery } from "../../hooks/useMediaQuery";
import { boundsOf, positionsOf, seedLayout, stepLayout, type LayoutPosition } from "./forceLayout";

/**
 * The code map: graphify's graph drawn, not described.
 *
 * The graph is rendered to a `<canvas>` because at several hundred nodes an SVG
 * DOM is thousands of elements that React reconciles on every pan. A canvas is
 * also invisible to assistive technology, so everything the map can do is also
 * reachable from the node list beside it -- that list is the accessible
 * interface, not a fallback, and it is what the tests drive.
 *
 * The layout runs in a Worker. When `Worker` is unavailable -- jsdom, or a
 * hardened environment -- the same pure functions run synchronously with a
 * smaller tick budget, so the map still draws rather than hanging on a message
 * that never arrives.
 */

const SETTLE_TICKS = 260;
const SYNC_TICKS = 90;
const PROGRESS_EVERY = 12;
const MIN_SCALE = 0.08;
const MAX_SCALE = 4;

interface Transform {
  scale: number;
  offsetX: number;
  offsetY: number;
}

type Positions = Record<string, LayoutPosition>;

/** One level of drill-down: a group by its opaque key, or a node by label. */
type TrailStep = { kind: "group" | "node"; value: string };

function readToken(element: HTMLElement | null, token: string, fallback: string): string {
  if (!element) return fallback;
  const value = getComputedStyle(element).getPropertyValue(token).trim();
  return value || fallback;
}

/** Node radius: groups scale with how many symbols they stand for. */
function radiusOf(node: GraphMapNode): number {
  const base = node.kind === "group" ? 9 : 5;
  return base + Math.min(22, Math.log2(Math.max(1, node.size)) * 3);
}

export function GraphView({
  workspaceId,
  onOpenFile,
  onExplain,
}: {
  workspaceId: string;
  onOpenFile?: (path: string, line: number | null) => void;
  /** Receives the node's unique graphify id, which `explain` accepts exactly. */
  onExplain?: (nodeId: string) => void;
}) {
  const [map, setMap] = useState<GraphMap | null>(null);
  const [positions, setPositions] = useState<Positions>({});
  const [loading, setLoading] = useState(true);
  const [settling, setSettling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  // A stack, so drilling in twice can be walked back out one level at a time.
  const [trail, setTrail] = useState<TrailStep[]>([]);
  const [transform, setTransform] = useState<Transform>({ scale: 1, offsetX: 0, offsetY: 0 });

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const frameRef = useRef<HTMLDivElement | null>(null);
  const workerRef = useRef<Worker | null>(null);
  const dragRef = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  const reducedMotion = useMediaQuery("(prefers-reduced-motion: reduce)");

  const step = trail.length ? trail[trail.length - 1] : undefined;
  const stepKind = step?.kind;
  const stepValue = step?.value;

  // -- data ---------------------------------------------------------------

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    backend
      .graphMap(
        workspaceId,
        stepKind === "group"
          ? { group: stepValue }
          : stepKind === "node"
            ? { focus: stepValue, depth: 2 }
            : {},
      )
      .then((next) => {
        if (cancelled) return;
        setMap(next);
        setSelected(null);
      })
      .catch((cause) => {
        if (cancelled) return;
        setMap(null);
        setError(cause instanceof Error ? cause.message : String(cause));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId, stepKind, stepValue]);

  // -- layout -------------------------------------------------------------

  useEffect(() => {
    if (!map || map.nodes.length === 0) {
      setPositions({});
      return;
    }
    const nodes = map.nodes.map((node) => ({ id: node.id, size: node.size }));
    const edges = map.edges.map((item) => ({
      source: item.source,
      target: item.target,
      weight: item.weight,
    }));

    let cancelled = false;
    setSettling(true);

    // Reduced motion still needs a settled layout -- it just must not be
    // watched arriving. Ask for the final positions only.
    const every = reducedMotion ? 0 : PROGRESS_EVERY;

    let worker: Worker | null = null;
    try {
      worker = new Worker(new URL("./graphLayout.worker.ts", import.meta.url), {
        type: "module",
      });
    } catch {
      worker = null;
    }

    if (worker) {
      workerRef.current = worker;
      worker.onmessage = (event: MessageEvent<{ positions: Positions; done: boolean }>) => {
        if (cancelled) return;
        setPositions(event.data.positions);
        if (event.data.done) setSettling(false);
      };
      worker.onerror = () => {
        if (cancelled) return;
        // A worker that fails to start must not leave an empty canvas.
        setPositions(positionsOf(stepLayout(seedLayout(nodes, edges), SYNC_TICKS)));
        setSettling(false);
      };
      worker.postMessage({ nodes, edges, ticks: SETTLE_TICKS, every });
    } else {
      setPositions(positionsOf(stepLayout(seedLayout(nodes, edges), SYNC_TICKS)));
      setSettling(false);
    }

    return () => {
      cancelled = true;
      worker?.terminate();
      workerRef.current = null;
    };
  }, [map, reducedMotion]);

  // -- viewport -----------------------------------------------------------

  const fit = useCallback(() => {
    const frame = frameRef.current;
    if (!frame || Object.keys(positions).length === 0) return;
    const bounds = boundsOf(positions);
    const width = frame.clientWidth || 1;
    const height = frame.clientHeight || 1;
    const spanX = Math.max(1, bounds.maxX - bounds.minX);
    const spanY = Math.max(1, bounds.maxY - bounds.minY);
    const padding = 60;
    const scale = Math.max(
      MIN_SCALE,
      Math.min(MAX_SCALE, Math.min((width - padding) / spanX, (height - padding) / spanY)),
    );
    setTransform({
      scale,
      offsetX: width / 2 - ((bounds.minX + bounds.maxX) / 2) * scale,
      offsetY: height / 2 - ((bounds.minY + bounds.maxY) / 2) * scale,
    });
  }, [positions]);

  // Refit whenever a new map settles, but not on every progress frame -- the
  // viewport would then chase the simulation and never hold still.
  useEffect(() => {
    if (!settling) fit();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [settling, map]);

  // Wheel zoom needs a native listener. React registers `onWheel` as passive,
  // so it cannot cancel the default, and the same gesture zoomed the map *and*
  // scrolled the panel under it. `zoomBy` reads only refs and a functional
  // state update, so the instance captured here never goes stale.
  useEffect(() => {
    const frame = frameRef.current;
    if (!frame) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      zoomBy(event.deltaY < 0 ? 1.1 : 0.9);
    };
    frame.addEventListener("wheel", onWheel, { passive: false });
    return () => frame.removeEventListener("wheel", onWheel);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [map]);

  // -- drawing ------------------------------------------------------------

  useEffect(() => {
    const canvas = canvasRef.current;
    const frame = frameRef.current;
    if (!canvas || !frame || !map) return;
    // jsdom has no 2D context; the accessible list below is still rendered, so
    // the component stays usable and testable without one.
    const context = canvas.getContext?.("2d");
    if (!context) return;

    const ratio = window.devicePixelRatio || 1;
    const width = frame.clientWidth || 1;
    const height = frame.clientHeight || 1;
    canvas.width = Math.floor(width * ratio);
    canvas.height = Math.floor(height * ratio);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);

    const accent = readToken(frame, "--accent", "#5b5bd6");
    const line = readToken(frame, "--line", "#d8d8e0");
    const text = readToken(frame, "--text", "#1b1b1f");
    const faint = readToken(frame, "--text-faint", "#8a8a95");
    const surface = readToken(frame, "--surface-raised", "#ffffff");

    const project = (point: LayoutPosition) => ({
      x: point.x * transform.scale + transform.offsetX,
      y: point.y * transform.scale + transform.offsetY,
    });

    context.lineWidth = 1;
    context.strokeStyle = line;
    context.globalAlpha = 0.55;
    for (const edge of map.edges) {
      const from = positions[edge.source];
      const to = positions[edge.target];
      if (!from || !to) continue;
      const a = project(from);
      const b = project(to);
      context.beginPath();
      context.moveTo(a.x, a.y);
      context.lineTo(b.x, b.y);
      context.stroke();
    }
    context.globalAlpha = 1;

    const labelled = transform.scale > 0.45;
    context.font = "12px system-ui, sans-serif";
    context.textAlign = "center";
    context.textBaseline = "middle";
    for (const node of map.nodes) {
      const point = positions[node.id];
      if (!point) continue;
      const { x, y } = project(point);
      const radius = radiusOf(node) * Math.min(1.4, Math.max(0.5, transform.scale));
      context.beginPath();
      context.arc(x, y, radius, 0, Math.PI * 2);
      context.fillStyle = node.id === selected ? accent : surface;
      context.fill();
      context.lineWidth = node.id === selected ? 2.5 : 1.5;
      context.strokeStyle = node.id === selected ? accent : faint;
      context.stroke();
      if (labelled) {
        context.fillStyle = text;
        context.fillText(node.label, x, y + radius + 10);
      }
    }
  }, [map, positions, transform, selected]);

  // -- interaction --------------------------------------------------------

  const nodeAt = useCallback(
    (clientX: number, clientY: number): GraphMapNode | null => {
      const frame = frameRef.current;
      if (!frame || !map) return null;
      const rect = frame.getBoundingClientRect();
      const x = clientX - rect.left;
      const y = clientY - rect.top;
      let best: GraphMapNode | null = null;
      let bestDistance = Infinity;
      for (const node of map.nodes) {
        const point = positions[node.id];
        if (!point) continue;
        const px = point.x * transform.scale + transform.offsetX;
        const py = point.y * transform.scale + transform.offsetY;
        const distance = Math.hypot(px - x, py - y);
        const radius = radiusOf(node) * Math.min(1.4, Math.max(0.5, transform.scale)) + 4;
        if (distance <= radius && distance < bestDistance) {
          best = node;
          bestDistance = distance;
        }
      }
      return best;
    },
    [map, positions, transform],
  );

  function zoomBy(factor: number) {
    setTransform((current) => {
      const frame = frameRef.current;
      const width = frame?.clientWidth ?? 0;
      const height = frame?.clientHeight ?? 0;
      const scale = Math.max(MIN_SCALE, Math.min(MAX_SCALE, current.scale * factor));
      const ratio = scale / current.scale;
      // Zoom about the centre of the viewport, so the thing being looked at
      // stays put instead of sliding toward a corner.
      return {
        scale,
        offsetX: width / 2 - (width / 2 - current.offsetX) * ratio,
        offsetY: height / 2 - (height / 2 - current.offsetY) * ratio,
      };
    });
  }

  function drillInto(node: GraphMapNode) {
    // A group is not a node: its label is a display name that no node carries,
    // and graphify can give two communities the same one. Drilling into a group
    // therefore asks for that group by its opaque key. A real node goes by its
    // id, never its label -- labels collide constantly (every `.__init__()`),
    // and the backend resolves a label to the *first* match, so drilling by
    // label landed on a different node for about one in six nodes of a real
    // graph. The scope line still reads well: the response names the node.
    setTrail((current) => [
      ...current,
      node.kind === "group"
        ? { kind: "group", value: node.group ?? node.label }
        : { kind: "node", value: node.id },
    ]);
  }

  const selectedNode = useMemo(
    () => map?.nodes.find((node) => node.id === selected) ?? null,
    [map, selected],
  );

  // -- render -------------------------------------------------------------

  if (loading && !map) {
    return (
      <div className="graph-map-loading">
        <Loader2 className="spin" size={16} aria-hidden /> Loading the code map…
      </div>
    );
  }

  if (error) {
    return (
      <div className="graph-map-empty">
        <p className="graph-panel-error">{error}</p>
        {trail.length > 0 && (
          <button type="button" onClick={() => setTrail((items) => items.slice(0, -1))}>
            <ArrowLeft size={13} aria-hidden /> Back
          </button>
        )}
      </div>
    );
  }

  if (!map || map.nodes.length === 0) {
    return (
      <div className="graph-map-empty">
        <p>This graph has nothing to draw yet.</p>
      </div>
    );
  }

  return (
    <div className="graph-map">
      <div className="graph-map-toolbar">
        {trail.length > 0 && (
          <button
            type="button"
            onClick={() => setTrail((items) => items.slice(0, -1))}
            aria-label="Back to the previous view"
          >
            <ArrowLeft size={13} aria-hidden /> Back
          </button>
        )}
        <span className="graph-map-scope">
          {map.mode === "overview"
            ? `${plural(map.total_nodes, "node")} in ${plural(
                map.nodes.length,
                map.grouped_by === "community" ? "community" : "folder",
                map.grouped_by === "community" ? "communities" : "folders",
              )}`
            : map.mode === "group"
              ? `In ${map.focus}`
              : `Around ${map.focus}`}
        </span>
        {map.truncated && (
          <span className="graph-map-truncated" role="status">
            Showing part of the graph — {map.total_nodes} nodes total.
          </span>
        )}
        {settling && (
          <span className="graph-map-settling" role="status">
            <Loader2 className="spin" size={12} aria-hidden /> Arranging…
          </span>
        )}
        <div className="graph-map-zoom">
          <button type="button" onClick={() => zoomBy(1.25)} aria-label="Zoom in">
            <ZoomIn size={13} aria-hidden />
          </button>
          <button type="button" onClick={() => zoomBy(0.8)} aria-label="Zoom out">
            <ZoomOut size={13} aria-hidden />
          </button>
          <button type="button" onClick={fit} aria-label="Fit the whole map">
            <Maximize2 size={13} aria-hidden />
          </button>
        </div>
      </div>

      <div
        className="graph-map-frame"
        ref={frameRef}
        onPointerDown={(event) => {
          dragRef.current = { x: event.clientX, y: event.clientY, moved: false };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerMove={(event) => {
          const drag = dragRef.current;
          if (!drag) return;
          const dx = event.clientX - drag.x;
          const dy = event.clientY - drag.y;
          if (Math.hypot(dx, dy) > 3) drag.moved = true;
          dragRef.current = { x: event.clientX, y: event.clientY, moved: drag.moved };
          setTransform((current) => ({
            ...current,
            offsetX: current.offsetX + dx,
            offsetY: current.offsetY + dy,
          }));
        }}
        onPointerUp={(event) => {
          const drag = dragRef.current;
          dragRef.current = null;
          event.currentTarget.releasePointerCapture?.(event.pointerId);
          // A pan that happens to end over a node is not a click on it.
          if (drag?.moved) return;
          setSelected(nodeAt(event.clientX, event.clientY)?.id ?? null);
        }}
        onDoubleClick={(event) => {
          const node = nodeAt(event.clientX, event.clientY);
          if (node) drillInto(node);
        }}
      >
        <canvas ref={canvasRef} className="graph-map-canvas" aria-hidden />
      </div>

      <div className="graph-map-side">
        <h4 id="graph-map-nodes-label">
          {map.mode === "overview" ? "Groups" : "Nodes"} ({map.nodes.length})
        </h4>
        {/*
          The canvas is `aria-hidden`; this list is the map's real interface for
          anyone not using a pointer, and every action available by clicking is
          available here too.
        */}
        <ul className="graph-map-nodes" aria-labelledby="graph-map-nodes-label">
          {map.nodes.map((node) => (
            <li key={node.id}>
              <button
                type="button"
                className={node.id === selected ? "selected" : undefined}
                aria-pressed={node.id === selected}
                onClick={() => setSelected(node.id)}
                onDoubleClick={() => drillInto(node)}
              >
                <span className="graph-map-node-label">{node.label}</span>
                <span className="graph-map-node-meta">
                  {node.kind === "group" ? plural(node.size, "node") : plural(node.degree, "link")}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </div>

      {selectedNode && (
        <div className="graph-map-detail" role="region" aria-label="Selected node">
          <strong>{selectedNode.label}</strong>
          {selectedNode.file && (
            <span className="graph-map-detail-file">
              {selectedNode.file}
              {selectedNode.line ? `:${selectedNode.line}` : ""}
            </span>
          )}
          <div className="graph-map-detail-actions">
            <button type="button" onClick={() => drillInto(selectedNode)}>
              <Crosshair size={13} aria-hidden /> Explore
            </button>
            {/* By id: `graphify explain` on a shared label refuses with
                "Ambiguous: matches N nodes"; the id names exactly one. */}
            {onExplain && selectedNode.kind !== "group" && (
              <button type="button" onClick={() => onExplain(selectedNode.id)}>
                Explain
              </button>
            )}
            {onOpenFile && selectedNode.file && (
              <button
                type="button"
                onClick={() => onOpenFile(selectedNode.file!, selectedNode.line)}
              >
                Open file
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

/** `1 node`, `3 nodes` — a count with its noun in the right number. */
function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : pluralForm}`;
}
