import { useEffect } from "react";
import { create } from "zustand";
import { backend } from "../api/client";
import type { RunRecord } from "../api/types";

/** Run states that mean work is still happening on the backend. */
export const ACTIVE_RUN_STATUSES: ReadonlySet<string> = new Set([
  "queued",
  "planning",
  "executing",
  "verifying",
  "awaiting_approval",
  "running",
]);

/**
 * Poll cadence. A run in flight changes state in seconds and the badge has to
 * keep up; an idle app changes nothing, and polling it often costs battery and
 * buries real activity in the backend log.
 */
const ACTIVE_POLL_MS = 2_000;
const IDLE_POLL_MS = 15_000;
/** While Flow is minimised and something runs: often enough to say it needs you. */
const HIDDEN_POLL_MS = 10_000;

interface RunsState {
  runs: RunRecord[];
  error: string | null;
  loaded: boolean;
  /** Bumped whenever a run starts, ends or changes state; lists refresh on it. */
  revision: number;
  pollNow: () => void;
  /** Reflect a local change (for example a cancel) before the next poll. */
  patchRun: (runId: string, patch: Partial<RunRecord>) => void;
}

/** `previousStatus` is null for a run that began since the last look. */
type TransitionListener = (run: RunRecord, previousStatus: string | null) => void;

let subscribers = 0;
let fastSubscribers = 0;
let timer = 0;
let inFlight = false;
let previous: Map<string, string> | null = null;
const transitionListeners = new Set<TransitionListener>();

/**
 * The one `/runs` poller. The session list and the Task Center both need run
 * state; each used to poll on its own timer, doubling the traffic.
 */
export const useRuns = create<RunsState>((set) => ({
  runs: [],
  error: null,
  loaded: false,
  revision: 0,
  pollNow: () => schedule(0),
  patchRun: (runId, patch) =>
    set((state) => ({
      runs: state.runs.map((run) => (run.id === runId ? { ...run, ...patch } : run)),
    })),
}));

async function tick(): Promise<void> {
  if (inFlight) return;
  inFlight = true;
  try {
    const rows = await backend.runs();
    const before = previous;
    let changed = before === null || before.size !== rows.length;
    if (before) {
      for (const run of rows) {
        const was = before.get(run.id);
        if (was === run.status) continue;
        changed = true;
        // A run already finished when first seen is history (an import, an
        // undone delete), not news. One already waiting on you is news.
        if (was === undefined && run.status !== "awaiting_approval") continue;
        for (const listener of transitionListeners) listener(run, was ?? null);
      }
    }
    previous = new Map(rows.map((run) => [run.id, run.status]));
    useRuns.setState((state) => ({
      runs: rows,
      error: null,
      loaded: true,
      revision: changed ? state.revision + 1 : state.revision,
    }));
  } catch (error) {
    useRuns.setState({
      error: error instanceof Error ? error.message : String(error),
      loaded: true,
    });
  } finally {
    inFlight = false;
  }
  if (subscribers > 0) schedule(nextDelay());
}

function anyActive(): boolean {
  return useRuns.getState().runs.some((run) => ACTIVE_RUN_STATUSES.has(run.status));
}

function nextDelay(): number {
  return anyActive() || fastSubscribers > 0 ? ACTIVE_POLL_MS : IDLE_POLL_MS;
}

function schedule(delay: number): void {
  window.clearTimeout(timer);
  if (subscribers === 0) return;
  if (document.hidden) {
    // A hidden window has no badge to keep fresh, so polling stops until it is
    // visible again -- unless something is running and the desktop app can
    // still say, from the background, that it needs you or is done.
    if (!window.flowDesktop || !anyActive()) return;
    delay = Math.max(delay, HIDDEN_POLL_MS);
  }
  timer = window.setTimeout(() => void tick(), delay);
}

/** Hidden or visible again: `schedule` decides what each means. */
function onVisibility(): void {
  schedule(0);
}

/** Keeps the shared poller running while mounted. `fast` asks for the quick cadence. */
export function useRunPolling(fast = false): void {
  useEffect(() => {
    subscribers += 1;
    if (fast) fastSubscribers += 1;
    if (subscribers === 1) document.addEventListener("visibilitychange", onVisibility);
    schedule(0);
    return () => {
      subscribers -= 1;
      if (fast) fastSubscribers -= 1;
      if (subscribers === 0) {
        window.clearTimeout(timer);
        document.removeEventListener("visibilitychange", onVisibility);
      }
    };
  }, [fast]);
}

/** Called once per observed status change (not on first load). */
export function onRunTransition(listener: TransitionListener): () => void {
  transitionListeners.add(listener);
  return () => {
    transitionListeners.delete(listener);
  };
}
