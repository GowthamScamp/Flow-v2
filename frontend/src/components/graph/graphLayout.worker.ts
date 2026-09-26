/**
 * Runs the code-map layout off the main thread.
 *
 * At the server's 1,500-node ceiling a single tick is ~1.1M pair calculations,
 * and a settle is a couple of hundred ticks. On the UI thread that is seconds
 * of frozen interface; here it is invisible, and positions are posted back
 * every few ticks so the map visibly settles instead of appearing all at once.
 *
 * The worker owns no policy: the caller decides how many ticks to run and
 * whether to animate. `GraphView` falls back to calling the same pure functions
 * synchronously when `Worker` is unavailable, which is how this stays testable
 * -- the algorithm is covered by `forceLayout.test.ts`, not through here.
 */

import {
  positionsOf,
  seedLayout,
  stepLayout,
  type LayoutInputEdge,
  type LayoutInputNode,
} from "./forceLayout";

export interface LayoutRequest {
  nodes: LayoutInputNode[];
  edges: LayoutInputEdge[];
  /** Total ticks to run before declaring the layout settled. */
  ticks: number;
  /** Post progress every this many ticks; 0 posts only the final positions. */
  every: number;
}

export interface LayoutProgress {
  positions: Record<string, { x: number; y: number }>;
  done: boolean;
}

self.onmessage = (event: MessageEvent<LayoutRequest>) => {
  const { nodes, edges, ticks, every } = event.data;
  const state = seedLayout(nodes, edges);
  const stride = every > 0 ? every : ticks;

  let completed = 0;
  while (completed < ticks) {
    const batch = Math.min(stride, ticks - completed);
    stepLayout(state, batch);
    completed += batch;
    const message: LayoutProgress = {
      positions: positionsOf(state),
      done: completed >= ticks,
    };
    self.postMessage(message);
  }
  // A zero-tick request still owes the caller a settled answer, or the map
  // would wait forever for a message that never comes.
  if (ticks <= 0) {
    self.postMessage({ positions: positionsOf(state), done: true } as LayoutProgress);
  }
};
