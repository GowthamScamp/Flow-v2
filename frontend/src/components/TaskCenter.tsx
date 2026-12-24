import * as Popover from "@radix-ui/react-popover";
import { CheckCircle2, CircleStop, Loader2, ListTodo, RotateCcw, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "../app/navigation";
import { backend } from "../api/client";
import type { RunRecord, SessionSummary } from "../api/types";
import { isNotFound } from "../lib/apiErrors";
import { sessionRoute } from "../lib/modeMemory";
import { runState, TASK_STATE_LABEL } from "../lib/runStatus";
import { formatAbsolute, formatRelative } from "../lib/time";
import { ACTIVE_RUN_STATUSES as ACTIVE, useRunPolling, useRuns } from "../store/runs";

/**
 * What is running, and what ran lately, in every task: a button in the top bar
 * and its list. Run state comes from the one shared poller (store/runs), which
 * polls quickly while the list is open. Telling you about a run you are not
 * looking at is not done here (hooks/useRunNotifications).
 */
export function TaskCenter({ sessions }: { sessions: SessionSummary[] }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [sessionRows, setSessionRows] = useState(sessions);
  const [status, setStatus] = useState("");
  useRunPolling(open);
  const allRuns = useRuns((state) => state.runs);
  const pollError = useRuns((state) => state.error);
  const pollNow = useRuns((state) => state.pollNow);
  const patchRun = useRuns((state) => state.patchRun);
  const runs = useMemo(() => allRuns.slice(0, 30), [allRuns]);
  const sessionsRef = useRef(sessionRows);
  sessionsRef.current = sessionRows;

  // Titles are the only thing the session list contributes here, and the set
  // rarely changes, so fetch it when the panel is actually being read, or when
  // a run names a task not looked up before. Once per task: a run whose task
  // is not in the list would otherwise fetch it again on every poll.
  const lookedUp = useRef(new Set<string>());
  /** Read for this opening already: the list changes at every poll, titles do not. */
  const readForOpening = useRef(false);
  useEffect(() => {
    if (!open) readForOpening.current = false;
    const known = new Set(sessionsRef.current.map((item) => item.id));
    const unknown = allRuns
      .map((run) => run.session_id)
      .filter((id) => !known.has(id) && !lookedUp.current.has(id));
    if ((!open || readForOpening.current) && !unknown.length) return;
    if (open) readForOpening.current = true;
    for (const id of unknown) lookedUp.current.add(id);
    void backend
      .sessions()
      .then(setSessionRows)
      .catch(() => undefined);
  }, [open, allRuns]);

  useEffect(() => {
    // Opening the panel switches to the fast cadence; refresh at once so the
    // list is never up to 15 s stale in front of someone reading it.
    if (open) pollNow();
  }, [open, pollNow]);

  const sessionsById = useMemo(
    () => new Map(sessionRows.map((session) => [session.id, session])),
    [sessionRows],
  );
  const activeCount = runs.filter((run) => ACTIVE.has(run.status)).length;

  /**
   * A run belongs to the mode its task was created in, and the wrong one would
   * mount the wrong workbench over its transcript. So a task not in the list
   * is asked for, rather than taken to be a Code session.
   */
  async function openTask(run: RunRecord) {
    try {
      const session = sessionsById.get(run.session_id) ?? (await backend.session(run.session_id));
      setStatus("");
      setOpen(false);
      navigate(sessionRoute(session.mode, run.session_id));
    } catch (error) {
      setStatus(
        isNotFound(error)
          ? "That task is no longer here. It may have been deleted."
          : error instanceof Error
            ? error.message
            : String(error),
      );
    }
  }

  async function cancel(run: RunRecord) {
    try {
      await backend.cancelRun(run.id);
      patchRun(run.id, { status: "cancelled" });
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button
          className="icon-button task-center-toolbar"
          aria-label={activeCount ? `Open Task Center, ${activeCount} active` : "Open Task Center"}
          title="Task Center"
        >
          <ListTodo aria-hidden size={16} />
          {activeCount > 0 && <b>{activeCount}</b>}
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content className="task-center" side="bottom" align="end" sideOffset={8}>
          <header>
            <div>
              <strong>Task Center</strong>
              <small>Runs continue while you navigate.</small>
            </div>
            <span>{activeCount} active</span>
          </header>
          <div className="task-center-list">
            {runs.slice(0, 12).map((run) => {
              const session = sessionsById.get(run.session_id);
              return (
                <article key={run.id}>
                  <button className="task-open" onClick={() => void openTask(run)}>
                    <RunIcon run={run} />
                    <span>
                      <strong>{session?.title ?? "A task"}</strong>
                      <small title={formatAbsolute(run.started_at)}>
                        {TASK_STATE_LABEL[runState(run)]} · {formatRelative(run.started_at)}
                      </small>
                    </span>
                  </button>
                  {ACTIVE.has(run.status) && (
                    <button
                      className="task-cancel"
                      onClick={() => void cancel(run)}
                      aria-label={`Stop ${session?.title ?? "this task"}`}
                      title="Stop"
                    >
                      <CircleStop aria-hidden size={14} />
                    </button>
                  )}
                </article>
              );
            })}
            {!runs.length && (
              <div className="hub-empty">
                <strong>Nothing has run yet</strong>
                <span>Tasks appear here while they work, and after.</span>
              </div>
            )}
          </div>
          {(status || pollError) && <p className="inline-status error">{status || pollError}</p>}
          <Popover.Arrow className="task-center-arrow" />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** The same states, in the same words, as the sidebar's Recents (lib/runStatus). */
function RunIcon({ run }: { run: RunRecord }) {
  const state = runState(run);
  if (state === "done") return <CheckCircle2 className="task-ok" aria-hidden size={15} />;
  if (state === "failed") return <XCircle className="task-error" aria-hidden size={15} />;
  if (state === "stopped") return <CircleStop aria-hidden size={15} />;
  if (state === "interrupted") return <RotateCcw aria-hidden size={15} />;
  return <Loader2 className="task-running" aria-hidden size={15} />;
}
