import { create } from "zustand";
import type { CodeGraphState } from "../api/types";

/**
 * What the open coding session hears about its code graph, outside the
 * transcript: build progress, the latest state, and which files just changed
 * (the agent's own edits arrive here first, then the watcher's).
 *
 * The map subscribes to refresh itself and to light up touched files; "Show in
 * graph" elsewhere in the workbench posts a focus request here.
 */

/** How long a touched file stays highlighted on the map. */
export const TOUCH_HIGHLIGHT_MS = 8_000;

export interface GraphFocusRequest {
  /** A workspace-relative path or a node id. */
  target: string;
  /** Distinguishes two requests for the same target. */
  nonce: number;
}

interface CodeGraphLiveState {
  state: CodeGraphState | null;
  progress: { phase: string | null; done: number; total: number } | null;
  error: string | null;
  /** Bumps on every applied update; the map refetches when it changes. */
  version: number;
  /** Path -> when it was last touched (ms since epoch). */
  touched: Record<string, number>;
  focus: GraphFocusRequest | null;
  /** The map is shown over the whole window rather than in its panel. */
  expanded: boolean;
  progressed: (progress: { phase: string | null; done: number; total: number }) => void;
  statusChanged: (state: CodeGraphState, error: string | null) => void;
  updated: (files: string[], version: number) => void;
  requestFocus: (target: string) => void;
  forgetTouched: (before: number) => void;
  setExpanded: (expanded: boolean) => void;
  reset: () => void;
}

let focusNonce = 0;

export const useCodeGraphLive = create<CodeGraphLiveState>((set) => ({
  state: null,
  progress: null,
  error: null,
  version: 0,
  touched: {},
  focus: null,
  expanded: false,
  progressed: (progress) =>
    set({ progress, state: progress.phase === "ready" ? "ready" : "building" }),
  statusChanged: (state, error) =>
    set((current) => ({ state, error, version: current.version + 1 })),
  updated: (files, version) =>
    set((current) => {
      const now = Date.now();
      const touched = { ...current.touched };
      for (const file of files) touched[file] = now;
      return { touched, version: Math.max(current.version + 1, version) };
    }),
  requestFocus: (target) => {
    focusNonce += 1;
    set({ focus: { target, nonce: focusNonce } });
  },
  forgetTouched: (before) =>
    set((current) => ({
      touched: Object.fromEntries(Object.entries(current.touched).filter(([, at]) => at >= before)),
    })),
  setExpanded: (expanded) => set({ expanded }),
  reset: () =>
    set({
      state: null,
      progress: null,
      error: null,
      version: 0,
      touched: {},
      focus: null,
      expanded: false,
    }),
}));
