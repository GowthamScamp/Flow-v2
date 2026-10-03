import { describe, expect, it } from "vitest";
import {
  boundsOf,
  positionsOf,
  runLayout,
  seedLayout,
  stepLayout,
  type LayoutInputEdge,
  type LayoutInputNode,
} from "./forceLayout";

/**
 * The layout is the one piece of the map with real behaviour to get wrong, and
 * it runs in a Worker where nothing observes it. These tests drive it directly.
 */

function nodes(...ids: string[]): LayoutInputNode[] {
  return ids.map((id) => ({ id }));
}

function edge(source: string, target: string, weight?: number): LayoutInputEdge {
  return weight === undefined ? { source, target } : { source, target, weight };
}

function distance(
  positions: Record<string, { x: number; y: number }>,
  a: string,
  b: string,
): number {
  return Math.hypot(positions[a].x - positions[b].x, positions[a].y - positions[b].y);
}

describe("seeding", () => {
  it("is deterministic, so a repository draws the same map every time", () => {
    const first = runLayout(nodes("a", "b", "c"), [edge("a", "b")]);
    const second = runLayout(nodes("a", "b", "c"), [edge("a", "b")]);

    expect(first).toEqual(second);
  });

  it("seeds a node from its own id, not from its position in the list", () => {
    // Adding a node must not reshuffle the others. The node checked here is the
    // one whose *index changes* -- "beta" moves from slot 0 to slot 1 -- because
    // a node whose index is unchanged would pass even with index-based seeding
    // and prove nothing.
    const before = positionsOf(seedLayout(nodes("beta"), []));
    const after = positionsOf(seedLayout(nodes("alpha", "beta"), []));

    expect(after.beta).toEqual(before.beta);
  });

  it("never starts two nodes on top of each other", () => {
    const positions = positionsOf(seedLayout(nodes("a", "b", "c", "d", "e"), []));
    const seen = new Set(Object.values(positions).map(({ x, y }) => `${x},${y}`));

    expect(seen.size).toBe(5);
  });

  it("gives a group standing for many symbols more mass than a lone node", () => {
    const state = seedLayout(
      [
        { id: "big", size: 256 },
        { id: "small", size: 1 },
      ],
      [],
    );

    expect(state.mass[0]).toBeGreaterThan(state.mass[1]);
  });
});

describe("forces", () => {
  it("pulls connected nodes closer than unconnected ones", () => {
    const positions = runLayout(nodes("a", "b", "c"), [edge("a", "b")]);

    // Measured: 114 vs 165 with the spring, 165 vs 165 without it -- so the gap
    // is asserted with margin rather than as a bare inequality that a broken
    // spring could still satisfy by a rounding error.
    expect(distance(positions, "a", "b")).toBeLessThan(distance(positions, "a", "c") - 20);
  });

  it("pushes unconnected nodes apart rather than leaving them piled up", () => {
    const settled = runLayout(nodes("a", "b"), []);

    // Measured: 144 with repulsion, 25 without it.
    expect(distance(settled, "a", "b")).toBeGreaterThan(100);
  });

  it("keeps a disconnected node from drifting away forever", () => {
    // Without the centering force an isolated node is only ever repelled, so it
    // accelerates outward and ends up thousands of units off-screen where no
    // sane zoom level can show it alongside the rest.
    const positions = runLayout(nodes("a", "b", "c", "lonely"), [edge("a", "b"), edge("b", "c")]);

    // Measured: 155 with the centering force, 413 without it.
    expect(Math.hypot(positions.lonely.x, positions.lonely.y)).toBeLessThan(250);
  });

  it("damps edge weight logarithmically so one busy link cannot dominate", () => {
    // Edge weight is the number of symbol-level edges behind a group link and
    // reaches the hundreds on a real repository. Asserted on the spring
    // constant rather than on a settled distance: at any graph size small
    // enough to compute in a test, linear and logarithmic weighting settle to
    // almost the same picture, so a distance assertion would not discriminate
    // however the threshold were chosen.
    const state = seedLayout(nodes("a", "b"), [edge("a", "b", 500)]);

    expect(state.links[0].strength).toBeLessThan(20);
    expect(state.links[0].strength).toBeGreaterThan(1);
  });

  it("separates coincident nodes instead of dividing by zero", () => {
    const state = seedLayout(nodes("a", "b"), []);
    state.x[0] = 0;
    state.y[0] = 0;
    state.x[1] = 0;
    state.y[1] = 0;
    stepLayout(state, 30);

    for (const value of [...state.x, ...state.y]) {
      expect(Number.isFinite(value)).toBe(true);
    }
    expect(Math.hypot(state.x[0] - state.x[1], state.y[0] - state.y[1])).toBeGreaterThan(0);
  });

  it("caps how far one tick may move a node", () => {
    // The safety valve for a hub that accumulates a large force: without it a
    // single tick can throw a node thousands of units away, and the viewport
    // fit then zooms out until the rest of the map is a dot. It does not fire
    // in ordinary graphs, so it is driven directly.
    const state = seedLayout(nodes("a", "b"), []);
    const startX = state.x[0];
    const startY = state.y[0];
    state.vx[0] = 10_000;
    state.vy[0] = 10_000;
    stepLayout(state, 1);

    expect(Math.hypot(state.x[0] - startX, state.y[0] - startY)).toBeLessThanOrEqual(41);
  });

  it("produces finite coordinates for every node in a dense graph", () => {
    const ids = Array.from({ length: 40 }, (_unused, index) => `n${index}`);
    const dense = ids.flatMap((id, index) => ids.slice(index + 1).map((other) => edge(id, other)));
    const positions = runLayout(nodes(...ids), dense, 60);

    for (const { x, y } of Object.values(positions)) {
      expect(Number.isFinite(x)).toBe(true);
      expect(Number.isFinite(y)).toBe(true);
    }
  });
});

describe("bookkeeping", () => {
  it("cools down, so the simulation settles instead of jittering forever", () => {
    const state = seedLayout(nodes("a", "b", "c"), [edge("a", "b")]);
    const start = state.alpha;
    stepLayout(state, 50);

    expect(state.alpha).toBeLessThan(start);
  });

  it("ignores an edge whose endpoints are not in the node list", () => {
    // The server already drops these, but a layout that indexed `undefined`
    // would write NaN into the arrays and blank the entire canvas.
    const state = seedLayout(nodes("a", "b"), [edge("a", "ghost"), edge("a", "b")]);

    expect(state.links).toHaveLength(1);
  });

  it("ignores a self-loop rather than applying a zero-length spring", () => {
    const state = seedLayout(nodes("a"), [edge("a", "a")]);

    expect(state.links).toHaveLength(0);
  });

  it("reports the bounding box a viewport needs to fit the map", () => {
    const bounds = boundsOf({ a: { x: -10, y: 5 }, b: { x: 30, y: -7 } });

    expect(bounds).toEqual({ minX: -10, minY: -7, maxX: 30, maxY: 5 });
  });

  it("reports an empty box for an empty layout instead of infinities", () => {
    expect(boundsOf({})).toEqual({ minX: 0, minY: 0, maxX: 0, maxY: 0 });
  });
});
