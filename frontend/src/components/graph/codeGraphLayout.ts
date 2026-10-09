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

export type LayoutMode = "force" | "hierarchy" | "radial";

export interface LayoutNode {
  id: string;
  /** Community or other grouping; seeds related nodes near each other. */
  group: number | null;
  size: number;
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
  /** Radial layouts put this node at the centre. */
  center?: string | null;
  iterations?: number;
  /** Positions to keep, so a refreshed map does not rearrange itself. */
  previous?: Positions;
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
  return forceAtlas2(graph, {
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
}

export function hierarchyLayout(request: LayoutRequest): Positions {
  if (request.nodes.length > MAX_HIERARCHY_NODES) return forceLayout(request);
  const graph = new DagreGraph({ multigraph: false });
  graph.setGraph({ rankdir: "LR", nodesep: 14, ranksep: 70, marginx: 10, marginy: 10 });
  graph.setDefaultEdgeLabel(() => ({}));
  for (const node of request.nodes) {
    graph.setNode(node.id, { width: 24 + node.size * 2, height: 14 + node.size });
  }
  const known = new Set(request.nodes.map((node) => node.id));
  for (const edge of request.edges) {
    if (edge.source !== edge.target && known.has(edge.source) && known.has(edge.target)) {
      graph.setEdge(edge.source, edge.target);
    }
  }
  dagreLayout(graph);
  const positions: Positions = {};
  for (const node of request.nodes) {
    const placed = graph.node(node.id) as { x?: number; y?: number } | undefined;
    // Graph coordinates grow upward; dagre's grow downward.
    positions[node.id] = { x: placed?.x ?? 0, y: -(placed?.y ?? 0) };
  }
  return positions;
}

/** Rings of hop distance around one node; the unreachable form an outer ring. */
export function radialLayout(request: LayoutRequest): Positions {
  const center =
    request.center && request.nodes.some((node) => node.id === request.center)
      ? request.center
      : request.nodes[0]?.id;
  if (!center) return {};
  const adjacency = new Map<string, Set<string>>();
  for (const node of request.nodes) adjacency.set(node.id, new Set());
  for (const edge of request.edges) {
    adjacency.get(edge.source)?.add(edge.target);
    adjacency.get(edge.target)?.add(edge.source);
  }
  const depth = new Map<string, number>([[center, 0]]);
  const queue = [center];
  while (queue.length) {
    const current = queue.shift()!;
    for (const next of adjacency.get(current) ?? []) {
      if (!depth.has(next)) {
        depth.set(next, depth.get(current)! + 1);
        queue.push(next);
      }
    }
  }
  const deepest = Math.max(0, ...depth.values());
  const rings = new Map<number, LayoutNode[]>();
  for (const node of request.nodes) {
    const ring = depth.get(node.id) ?? deepest + 1;
    rings.set(ring, [...(rings.get(ring) ?? []), node]);
  }
  const positions: Positions = { [center]: { x: 0, y: 0 } };
  for (const [ring, members] of rings) {
    if (ring === 0) continue;
    members.sort((a, b) => (a.group ?? -1) - (b.group ?? -1) || a.id.localeCompare(b.id));
    const radius = ring * 120 + Math.max(0, members.length - 12) * 4;
    members.forEach((node, index) => {
      const angle = (2 * Math.PI * index) / members.length + ring * 0.35;
      positions[node.id] = { x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
    });
  }
  return positions;
}

export function computeLayout(request: LayoutRequest): Positions {
  if (request.mode === "hierarchy") return hierarchyLayout(request);
  if (request.mode === "radial") return radialLayout(request);
  return forceLayout(request);
}
