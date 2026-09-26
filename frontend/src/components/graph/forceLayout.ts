/**
 * A small deterministic force-directed layout for the code map.
 *
 * Deliberately hand-written rather than pulled from d3-force: the only external
 * scripts this app may load are its own bundle, the layout it needs is the
 * textbook one, and a graph layout is the kind of dependency that arrives with
 * a DOM coupling and a transitive tree. This is ~120 lines and it is testable.
 *
 * **Deterministic by construction.** Positions are seeded from a hash of the
 * node id, never from `Math.random()`. Two consequences, both wanted: the same
 * repository always draws the same map, so the picture a person builds of their
 * own codebase survives a reload; and a test can assert exact geometry instead
 * of settling for "roughly apart".
 *
 * Barnes-Hut is not implemented. Repulsion is O(n²) per tick, which at the
 * server's 1,500-node ceiling is 2.25M distance calculations per tick — fine in
 * a worker, and the reason the caller is expected to run this off the main
 * thread for anything but a small graph.
 */

export interface LayoutInputNode {
  id: string;
  /** Group super-nodes stand for many symbols and are laid out heavier. */
  size?: number;
}

export interface LayoutInputEdge {
  source: string;
  target: string;
  weight?: number;
}

export interface LayoutPosition {
  x: number;
  y: number;
}

export interface LayoutState {
  ids: string[];
  x: Float64Array;
  y: Float64Array;
  vx: Float64Array;
  vy: Float64Array;
  mass: Float64Array;
  /** Edge endpoints as indices into `ids`, resolved once. */
  links: { source: number; target: number; strength: number }[];
  alpha: number;
}

/** How strongly connected nodes pull together, per unit of edge weight. */
const SPRING = 0.02;
const SPRING_LENGTH = 90;
/** How strongly every pair pushes apart. */
const REPULSION = 9_000;
/** Pull toward the origin, so disconnected components cannot drift away. */
const CENTERING = 0.006;
const DAMPING = 0.82;
/** Cap per-tick displacement so a dense hub cannot fling itself off-screen. */
const MAX_STEP = 40;
const ALPHA_DECAY = 0.985;
const MIN_DISTANCE = 1;

/**
 * A stable 32-bit hash. Seeding from the id rather than a counter means adding
 * one node does not reshuffle every other node's starting position.
 */
function hash(value: string): number {
  let h = 2166136261;
  for (let i = 0; i < value.length; i += 1) {
    h ^= value.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

export function seedLayout(
  nodes: LayoutInputNode[],
  edges: LayoutInputEdge[]
): LayoutState {
  const ids = nodes.map((node) => node.id);
  const index = new Map(ids.map((id, position) => [id, position]));
  const count = ids.length;
  const x = new Float64Array(count);
  const y = new Float64Array(count);
  const mass = new Float64Array(count);

  for (let i = 0; i < count; i += 1) {
    const seed = hash(ids[i]);
    // Both polar coordinates come from the id's hash, never from `i`. Deriving
    // the radius from the index instead -- a spiral, which packs the start
    // positions more evenly -- would have meant that inserting one node shifted
    // every later node's seed, so a single new function redrew the whole map.
    // Even separation is worth less than a map that stays recognisable.
    const angle = ((seed % 10_000) / 10_000) * Math.PI * 2;
    const radius = 40 + (((seed >>> 13) % 1_000) / 1_000) * 420;
    x[i] = Math.cos(angle) * radius;
    y[i] = Math.sin(angle) * radius;
    mass[i] = 1 + Math.log2(Math.max(1, nodes[i].size ?? 1));
  }

  const links: LayoutState["links"] = [];
  for (const edge of edges) {
    const source = index.get(edge.source);
    const target = index.get(edge.target);
    if (source === undefined || target === undefined || source === target) continue;
    links.push({
      source,
      target,
      // A group pair joined by 200 symbol edges should not be 200x stiffer than
      // one joined by two, or the map collapses onto its busiest link.
      strength: 1 + Math.log2(Math.max(1, edge.weight ?? 1)),
    });
  }

  return {
    ids,
    x,
    y,
    vx: new Float64Array(count),
    vy: new Float64Array(count),
    mass,
    links,
    alpha: 1,
  };
}

/** Advance the simulation in place by `ticks` steps. */
export function stepLayout(state: LayoutState, ticks = 1): LayoutState {
  const { x, y, vx, vy, mass, links } = state;
  const count = state.ids.length;

  for (let tick = 0; tick < ticks; tick += 1) {
    for (let i = 0; i < count; i += 1) {
      for (let j = i + 1; j < count; j += 1) {
        let dx = x[i] - x[j];
        let dy = y[i] - y[j];
        let distanceSquared = dx * dx + dy * dy;
        if (distanceSquared < MIN_DISTANCE) {
          // Exactly coincident nodes have no direction to separate along.
          // Nudge them apart deterministically by index rather than randomly.
          dx = (i - j) * 0.01 || 0.01;
          dy = 0.01;
          distanceSquared = dx * dx + dy * dy;
        }
        const distance = Math.sqrt(distanceSquared);
        const force = (REPULSION * mass[i] * mass[j]) / distanceSquared;
        const fx = (dx / distance) * force;
        const fy = (dy / distance) * force;
        vx[i] += fx / mass[i];
        vy[i] += fy / mass[i];
        vx[j] -= fx / mass[j];
        vy[j] -= fy / mass[j];
      }
    }

    for (const link of links) {
      const { source, target, strength } = link;
      const dx = x[target] - x[source];
      const dy = y[target] - y[source];
      const distance = Math.sqrt(dx * dx + dy * dy) || MIN_DISTANCE;
      const force = (distance - SPRING_LENGTH) * SPRING * strength;
      const fx = (dx / distance) * force;
      const fy = (dy / distance) * force;
      vx[source] += fx / mass[source];
      vy[source] += fy / mass[source];
      vx[target] -= fx / mass[target];
      vy[target] -= fy / mass[target];
    }

    for (let i = 0; i < count; i += 1) {
      vx[i] -= x[i] * CENTERING;
      vy[i] -= y[i] * CENTERING;
      vx[i] *= DAMPING;
      vy[i] *= DAMPING;
      const step = Math.hypot(vx[i], vy[i]) * state.alpha;
      if (step > MAX_STEP) {
        const scale = MAX_STEP / step;
        vx[i] *= scale;
        vy[i] *= scale;
      }
      x[i] += vx[i] * state.alpha;
      y[i] += vy[i] * state.alpha;
    }

    state.alpha *= ALPHA_DECAY;
  }
  return state;
}

export function positionsOf(state: LayoutState): Record<string, LayoutPosition> {
  const positions: Record<string, LayoutPosition> = {};
  for (let i = 0; i < state.ids.length; i += 1) {
    positions[state.ids[i]] = { x: state.x[i], y: state.y[i] };
  }
  return positions;
}

/** Seed, settle, and read off final positions — the one-shot convenience. */
export function runLayout(
  nodes: LayoutInputNode[],
  edges: LayoutInputEdge[],
  ticks = 220
): Record<string, LayoutPosition> {
  return positionsOf(stepLayout(seedLayout(nodes, edges), ticks));
}

/** The bounding box of a settled layout, for fitting it to a viewport. */
export function boundsOf(positions: Record<string, LayoutPosition>): {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
} {
  let minX = Infinity;
  let minY = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  for (const { x, y } of Object.values(positions)) {
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
  }
  if (!Number.isFinite(minX)) return { minX: 0, minY: 0, maxX: 0, maxY: 0 };
  return { minX, minY, maxX, maxY };
}
