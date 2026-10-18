import { useEffect } from "react";
import { useResearchRun } from "../store/researchRun";
import { useSession } from "../store/session";

/**
 * A system notification when something needs you and you are elsewhere: a run
 * of more than a minute that ends, or a research plan waiting for review.
 * Only while Flow is in the background, only in the desktop app (the browser
 * has no bridge), and never for a run you stopped yourself.
 */

/** Runs shorter than this end while you are still watching. */
export const LONG_RUN_MS = 60_000;

export type RunOutcome = "finished" | "failed" | "stopped";

export function runEndedMessage(
  mode: string,
  outcome: RunOutcome,
  elapsedMs: number,
  reportReady: boolean,
): { title: string; body: string } | null {
  if (outcome === "stopped") return null;
  const minutes = Math.max(1, Math.round(elapsedMs / 60_000));
  const took = `It took ${minutes} minute${minutes === 1 ? "" : "s"}.`;
  if (outcome === "failed") {
    const what =
      mode === "research" ? "Research" : mode === "chat" ? "The reply" : "The coding run";
    return {
      title: `${what} stopped with an error`,
      body: `${took} Open Flow to see what happened.`,
    };
  }
  if (mode === "research") {
    return reportReady
      ? { title: "Research report ready", body: `${took} Open Flow to read it.` }
      : { title: "Research finished", body: `${took} Open Flow to see the answer.` };
  }
  if (mode === "chat") return { title: "Reply ready", body: `${took} Open Flow to read it.` };
  return { title: "Coding run finished", body: `${took} Open Flow to review the changes.` };
}

function away(): boolean {
  return document.visibilityState === "hidden" || !document.hasFocus();
}

function notify(title: string, body: string): void {
  window.flowDesktop?.notify(title, body).catch(() => undefined);
}

function outcomeOf(): RunOutcome {
  const state = useSession.getState();
  if (state.agentState === "stopped") return "stopped";
  const last = state.timeline[state.timeline.length - 1];
  return last?.kind === "error" && last.code !== "stopped" ? "failed" : "finished";
}

export function useRunNotifications(enabled: boolean): void {
  useEffect(() => {
    if (!enabled || !window.flowDesktop) return;
    let startedAt: number | null = useSession.getState().busy ? Date.now() : null;
    const stopSession = useSession.subscribe((state, previous) => {
      if (state.busy && !previous.busy) startedAt = Date.now();
      if (!state.busy && previous.busy && startedAt !== null) {
        const elapsed = Date.now() - startedAt;
        startedAt = null;
        if (elapsed < LONG_RUN_MS || !away()) return;
        const message = runEndedMessage(
          state.mode,
          outcomeOf(),
          elapsed,
          useResearchRun.getState().run.verification !== null,
        );
        if (message) notify(message.title, message.body);
      }
    });
    const stopResearch = useResearchRun.subscribe((state, previous) => {
      if (state.run.plan?.awaiting && !previous.run.plan?.awaiting && away()) {
        notify("Research plan ready", "Review the plan and start the research when you are ready.");
      }
    });
    return () => {
      stopSession();
      stopResearch();
    };
  }, [enabled]);
}
