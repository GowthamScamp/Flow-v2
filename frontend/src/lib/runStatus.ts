import type { RunRecord } from "../api/types";
import { ACTIVE_RUN_STATUSES } from "../store/runs";

/**
 * What a task's runs say about it, in the words of UX.md §3, shared by the
 * sidebar's Recents and the Task Center so one task never reads two ways.
 *
 * - `needs-you`: a run is waiting on an approval: the one state worth
 *   interrupting for.
 * - `working`: a run is under way.
 * - `failed`, `stopped`, `interrupted`: how the latest run ended, when it did
 *   not finish. "Interrupted" is the backend's own mark for a run that lost its
 *   process (`backend_restarted`), which is not the task's fault.
 * - `done`: the latest run finished.
 *
 * A run record keeps no step number, and its "planning" state covers the whole
 * time the model streams an answer, so "Working · step 3" and "Waiting for the
 * model" are not offered: either would be a guess.
 */
export type TaskState = "needs-you" | "working" | "failed" | "stopped" | "interrupted" | "done";

export const TASK_STATE_LABEL: Record<TaskState, string> = {
  "needs-you": "Needs you",
  working: "Working",
  failed: "Failed",
  stopped: "Stopped",
  interrupted: "Interrupted",
  done: "Done",
};

/**
 * What a run was ("chat", "research", "coding"), or null when it was not kept.
 * Its task can hold runs of both of Work's kinds, and be set to the other since.
 */
export function runMode(run: Pick<RunRecord, "snapshot">): string | null {
  const mode = run.snapshot?.mode;
  return typeof mode === "string" ? mode : null;
}

/** One run's state, as the Task Center lists runs one by one. */
export function runState(run: Pick<RunRecord, "status" | "outcome" | "error_code">): TaskState {
  if (run.status === "awaiting_approval") return "needs-you";
  if (ACTIVE_RUN_STATUSES.has(run.status)) return "working";
  if (run.status === "cancelled") return "stopped";
  if (run.status === "failed") {
    return run.outcome === "interrupted" || run.error_code === "backend_restarted"
      ? "interrupted"
      : "failed";
  }
  return "done";
}

/**
 * Each task's state from the runs the shared poller holds.
 *
 * A task with any run waiting on an approval needs you, whatever its other runs
 * are doing; failing that, any run under way means it is working. Otherwise the
 * latest run says how it ended. `runs` arrives newest first from `/runs`, but
 * the latest is picked by start time so the order is not load-bearing.
 */
export function taskStates(runs: readonly RunRecord[]): Map<string, TaskState> {
  const latest = new Map<string, RunRecord>();
  const waiting = new Set<string>();
  const working = new Set<string>();
  for (const run of runs) {
    const state = runState(run);
    if (state === "needs-you") waiting.add(run.session_id);
    else if (state === "working") working.add(run.session_id);
    const known = latest.get(run.session_id);
    if (!known || run.started_at > known.started_at) latest.set(run.session_id, run);
  }
  const states = new Map<string, TaskState>();
  for (const [sessionId, run] of latest) {
    if (waiting.has(sessionId)) states.set(sessionId, "needs-you");
    else if (working.has(sessionId)) states.set(sessionId, "working");
    else states.set(sessionId, runState(run));
  }
  return states;
}
