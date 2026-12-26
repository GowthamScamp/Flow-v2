import { useEffect, useRef } from "react";
import { backend } from "../api/client";
import type { RunRecord } from "../api/types";
import { isNotFound } from "../lib/apiErrors";
import { appModeOf, sessionRoute } from "../lib/modeMemory";
import { runMode, runState } from "../lib/runStatus";
import { onRunTransition, useRunPolling } from "../store/runs";
import { useSession } from "../store/session";
import { toast, useToasts } from "../store/toasts";

/**
 * Tells you when a task needs you, or is done, and you are not looking at it.
 *
 * One place decides, for every task, from the shared run poller:
 *
 * - Flow is in the background: a system notification when a task needs you, or
 *   when a run of a minute or more ends. Clicking it opens the task. Settings →
 *   Desktop turns these off.
 * - Flow is in front, with another task open: a toast with Open.
 * - The task is on screen in front of you, or you stopped it: nothing.
 */

/** Runs shorter than this end while you are still watching. */
export const LONG_RUN_MS = 60_000;

/** Long enough to be noticed; the task's row in the sidebar says it after that. */
const NEEDS_YOU_TOAST_MS = 20_000;

export type RunOutcome = "finished" | "failed";

export function needsYouMessage(title: string): { title: string; body: string } {
  return {
    title: `Flow needs you: ${title}`,
    body: "It is waiting for your answer before it goes on.",
  };
}

/** What a finished run's notification says. `mode` is the mode it ran in. */
export function runEndedMessage(
  mode: string,
  outcome: RunOutcome,
  elapsedMs: number,
  title: string,
): { title: string; body: string } {
  const minutes = Math.max(1, Math.round(elapsedMs / 60_000));
  const took = `“${title}” took ${minutes} minute${minutes === 1 ? "" : "s"}.`;
  const code = appModeOf(mode) === "coding";
  if (outcome === "failed") {
    const what = mode === "research" ? "Research" : code ? "The code session" : "The task";
    return {
      title: `${what} stopped with an error`,
      body: `${took} Open Flow to see what happened.`,
    };
  }
  if (mode === "research") {
    return { title: "Research finished", body: `${took} Open Flow to read it.` };
  }
  if (code) {
    return { title: "Code session finished", body: `${took} Open Flow to review the changes.` };
  }
  return { title: "Task done", body: `${took} Open Flow to see the result.` };
}

function away(): boolean {
  return document.visibilityState === "hidden" || !document.hasFocus();
}

function onScreen(sessionId: string): boolean {
  return useSession.getState().sessionId === sessionId;
}

/** The task's name and mode, or null when it has been deleted. */
async function taskOf(sessionId: string): Promise<{ title: string; mode: string } | null> {
  try {
    const row = await backend.session(sessionId);
    return { title: row.title, mode: row.mode };
  } catch (error) {
    if (isNotFound(error)) return null;
    // The news matters more than the name.
    return { title: "a task", mode: "work" };
  }
}

/**
 * @param enabled whether system notifications are on (toasts always are)
 * @param onOpen goes to a task's route
 */
export function useRunNotifications(enabled: boolean, onOpen: (route: string) => void): void {
  useRunPolling();
  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;
  const openRef = useRef(onOpen);
  openRef.current = onOpen;

  // A clicked notification: the shell brings Flow forward and names the task.
  useEffect(() => window.flowDesktop?.onOpenRoute?.((route) => openRef.current(route)), []);

  useEffect(() => {
    /** The toast that says a run needs you, to take back once it no longer does. */
    const waiting = new Map<string, string>();

    async function tell(run: RunRecord): Promise<void> {
      const state = runState(run);
      if (state !== "needs-you" && state !== "done" && state !== "failed") return;
      const background = away();
      if (!background && onScreen(run.session_id)) return;

      const elapsedMs = ((run.completed_at ?? Date.now() / 1000) - run.started_at) * 1000;
      const needsYou = state === "needs-you";
      if (background) {
        if (!enabledRef.current || !window.flowDesktop) return;
        if (!needsYou && elapsedMs < LONG_RUN_MS) return;
      }

      const task = await taskOf(run.session_id);
      if (!task) return;
      const route = sessionRoute(task.mode, run.session_id);

      if (background) {
        const message = needsYou
          ? needsYouMessage(task.title)
          : runEndedMessage(
              runMode(run) ?? task.mode,
              state === "failed" ? "failed" : "finished",
              elapsedMs,
              task.title,
            );
        await window.flowDesktop
          ?.notify(message.title, message.body, { route, attention: needsYou })
          .catch(() => undefined);
        return;
      }
      // Opened while its name was being looked up.
      if (onScreen(run.session_id)) return;
      const id = toast({
        level: needsYou ? "warning" : state === "failed" ? "error" : "success",
        title: needsYou
          ? `“${task.title}” needs you`
          : state === "failed"
            ? `“${task.title}” stopped with an error`
            : `“${task.title}” is done`,
        ...(needsYou
          ? { message: "It is waiting for your answer.", timeoutMs: NEEDS_YOU_TOAST_MS }
          : {}),
        action: { label: "Open", run: () => openRef.current(route) },
      });
      if (needsYou) waiting.set(run.id, id);
    }

    return onRunTransition((run) => {
      const answered = waiting.get(run.id);
      if (answered) {
        waiting.delete(run.id);
        useToasts.getState().dismiss(answered);
      }
      void tell(run);
    });
  }, []);
}
