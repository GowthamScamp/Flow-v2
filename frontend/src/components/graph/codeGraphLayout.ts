import { Graph as DagreGraph, layout as dagreLayout } from "@dagrejs/dagre";
import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";

/**
 * Layouts for the code map, as pure functions.
 *
 * They run in a Worker (`codeGraphLayout.worker.ts`) so a few thousand nodes
 * never block the UI thread, and synchronously -- with a smaller budget -- where
 * no Worker exists (jsdom, a hardened renderer), so the map still draws.
 */

/** Force for areas, files and symbols; a hierarchy for the folder tree. */
export type LayoutMode = "force" | "hierarchy";

export interface LayoutNode {
  id: string;
  /** Community or other grouping; seeds related nodes near each other. */
  group: number | null;
  size: number;
  /** Drawn beside the node at rest; given, the layout keeps it clear of others. */
  label?: string;
}

export interface LayoutEdge {
  source: string;
  target: string;
  weight: number;
}

export interface LayoutRequest {
  nodes: LayoutNode[];
  edges: LayoutEdge[];
  mode: LayoutMode;
  iterations?: number;
  /** Positions to keep, so a refreshed map does not rearrange itself. */
  previous?: Positions;
  /** The canvas width in pixels, which decides how much room a label takes. */
  widthPx?: number;
}

export type Positions = Record<string, { x: number; y: number }>;

/** Hierarchical layout is quadratic-ish; past this the force layout is used. */
export const MAX_HIERARCHY_NODES = 1_200;

/** A stable pseudo-random number in [0, 1) for a string. */
export function hashUnit(value: string): number {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return ((hash >>> 0) % 10_000) / 10_000;
}

/** Start positions: kept where known, otherwise grouped on a circle. */
export function seedPositions(nodes: LayoutNode[], previous: Positions = {}): Positions {
  const groups = [...new Set(nodes.map((node) => node.group ?? -1))].sort((a, b) => a - b);
  const radius = 40 * Math.sqrt(Math.max(1, nodes.length));
  const positions: Positions = {};
  for (const node of nodes) {
    const kept = previous[node.id];
    if (kept) {
      positions[node.id] = { ...kept };
      continue;
    }
    const groupIndex = groups.indexOf(node.group ?? -1);
    const angle = (2 * Math.PI * groupIndex) / Math.max(1, groups.length);
    const spread = radius * 0.35;
    positions[node.id] = {
      x: Math.cos(angle) * radius * 0.6 + (hashUnit(node.id) - 0.5) * spread,
      y: Math.sin(angle) * radius * 0.6 + (hashUnit(`${node.id}:y`) - 0.5) * spread,
    };
  }
  return positions;
}

function buildGraph(request: LayoutRequest, positions: Positions): Graph {
  const graph = new Graph({ type: "undirected", multi: false, allowSelfLoops: false });
  for (const node of request.nodes) {
    graph.addNode(node.id, { ...positions[node.id], size: node.size });
  }
  for (const edge of request.edges) {
    if (
      edge.source !== edge.target &&
      graph.hasNode(edge.source) &&
      graph.hasNode(edge.target) &&
      !graph.hasEdge(edge.source, edge.target)
    ) {
      graph.addEdge(edge.source, edge.target, { weight: Math.max(0.1, edge.weight) });
    }
  }
  return graph;
}

/** Above this many nodes, labels are not all drawn anyway. */
const MAX_SEPARATED_NODES = 80;
const LABEL_CHAR_PX = 7.5;
const LABEL_HEIGHT_PX = 26;
const NODE_GUTTER_PX = 34;
const SEPARATION_ROUNDS = 80;

/**
 * Move labelled nodes apart until no two labels overlap. A force layout
 * thinks in points, so what it leaves unlinked it piles together, and the
 * names of the areas are the point of drawing them.
 */
export function separateLabels(
  positions: Positions,
  nodes: LayoutNode[],
  widthPx = 800,
): Positions {
  const boxes = nodes
    .filter((node) => positions[node.id])
    .map((node) => ({
      id: node.id,
      x: positions[node.id].x,
      y: positions[node.id].y,
      width: NODE_GUTTER_PX + (node.label?.length ?? 0) * LABEL_CHAR_PX,
    }));
  for (let round = 0; round < SEPARATION_ROUNDS; round += 1) {
    const xs = boxes.map((box) => box.x);
    const ys = boxes.map((box) => box.y);
    const span = Math.max(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys));
    const perPx = (span || 1) / widthPx;
    let moved = false;
    for (let i = 0; i < boxes.length; i += 1) {
      for (let j = i + 1; j < boxes.length; j += 1) {
        const a = boxes[i];
        const b = boxes[j];
        const across = Math.min(a.x + a.width * perPx, b.x + b.width * perPx) - Math.max(a.x, b.x);
        const down = LABEL_HEIGHT_PX * perPx - Math.abs(a.y - b.y);
        if (across <= 0 || down <= 0) continue;
        moved = true;
        // Up and down costs a label far less room than side to side.
        const direction = a.y > b.y || (a.y === b.y && a.id > b.id) ? 1 : -1;
        a.y += (direction * down) / 2 + direction * perPx;
        b.y -= (direction * down) / 2 + direction * perPx;
      }
    }
    if (!moved) break;
  }
  const separated: Positions = { ...positions };
  for (const box of boxes) separated[box.id] = { x: box.x, y: box.y };
  return separated;
}

export function forceLayout(request: LayoutRequest): Positions {
  const seeded = seedPositions(request.nodes, request.previous);
  if (request.nodes.length < 2) return seeded;
  const graph = buildGraph(request, seeded);
  const inferred = forceAtlas2.inferSettings(graph);
  const keptCount = request.previous
    ? request.nodes.filter((node) => request.previous?.[node.id]).length
    : 0;
  // A refresh that keeps most positions only needs to settle the newcomers.
  const fresh = keptCount < request.nodes.length * 0.8;
  const iterations = request.iterations ?? (fresh ? 300 : 60);
  const placed = forceAtlas2(graph, {
    iterations,
    getEdgeWeight: "weight",
    settings: {
      ...inferred,
      barnesHutOptimize: graph.order > 400,
      linLogMode: true,
      outboundAttractionDistribution: true,
      adjustSizes: false,
    },
  });
  return request.nodes.length <= MAX_SEPARATED_NODES && request.nodes.some((node) => node.label)
    ? separateLabels(placed, request.nodes, request.widthPx)
    : placed;
}

/** Room for a label beside each node that has no links to place it by. */
const LOOSE_CELL = { width: 170, height: 90 };

export function hierarchyLayout(request: LayoutRequest): Positions {
  if (request.nodes.length > MAX_HIERARCHY_NODES) return forceLayout(request);
  const known = new Set(request.nodes.map((node) => node.id));
  const edges = request.edges.filter(
    (edge) => edge.source !== edge.target && known.has(edge.source) && known.has(edge.target),
  );
  const linked = new Set(edges.flatMap((edge) => [edge.source, edge.target]));
  const graph = new DagreGraph({ multigraph: false });
  graph.setGraph({ rankdir: "LR", nodesep: 14, ranksep: 70, marginx: 10, marginy: 10 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const node of request.nodes) {
    if (linked.has(node.id)) {
      graph.setNode(node.id, { width: 24 + node.size * 2, height: 14 + node.size });
    }
  }
  for (const edge of edges) graph.setEdge(edge.source, edge.target);
  dagreLayout(graph);
  const positions: Positions = {};
  let lowest = 0;
  for (const node of request.nodes) {
    if (!linked.has(node.id)) continue;
    const placed = graph.node(node.id) as { x?: number; y?: number } | undefined;
    // Graph coordinates grow upward; dagre's grow downward.
    positions[node.id] = { x: placed?.x ?? 0, y: -(placed?.y ?? 0) };
    lowest = Math.max(lowest, placed?.y ?? 0);
  }
  // A hierarchy has nowhere to put what has no links, and stacking it in one
  // column left most of the map empty: a grid under the linked part fills it.
  const loose = request.nodes.filter((node) => !linked.has(node.id));
  const columns = Math.max(1, Math.ceil(Math.sqrt(loose.length * 1.6)));
  loose.forEach((node, index) => {
    positions[node.id] = {
      x: (index % columns) * LOOSE_CELL.width,
      y:
        -(lowest + (linked.size ? LOOSE_CELL.height : 0)) -
        Math.floor(index / columns) * LOOSE_CELL.height,
    };
  });
  return positions;
}

export function computeLayout(request: LayoutRequest): Positions {
  if (request.mode === "hierarchy") return hierarchyLayout(request);
  return forceLayout(request);
}
