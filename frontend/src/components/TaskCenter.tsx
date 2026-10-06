import * as Popover from "@radix-ui/react-popover";
import { CheckCircle2, CircleStop, Clock3, Loader2, ListTodo, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "../app/navigation";
import { backend } from "../api/client";
import type { RunRecord, SessionSummary } from "../api/types";
import { formatAbsolute, formatRelative } from "../lib/time";
import {
  ACTIVE_RUN_STATUSES as ACTIVE,
  onRunTransition,
  useRunPolling,
  useRuns,
} from "../store/runs";
import { UsageDetails } from "./UsageDetails";

/**
 * `floating` is the corner button used on the hub screens. Inside a
 * conversation that corner belongs to the composer -- the floating button sat
 * on top of Send in any window narrower than about 1,100px -- so the workbench
 * mounts the `toolbar` variant in its top bar instead. Run state comes from the
 * one shared poller (store/runs), which polls quickly while this panel is open.
 */
export function TaskCenter({
  sessions,
  variant = "floating",
}: {
  sessions: SessionSummary[];
  variant?: "floating" | "toolbar";
}) {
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
  // rarely changes — so fetch it when the panel is actually being read, or
  // when a run names a session we cannot label yet.
  useEffect(() => {
    const known = new Set(sessionsRef.current.map((item) => item.id));
    if (!open && !allRuns.some((run) => !known.has(run.session_id))) return;
    let active = true;
    void backend
      .sessions()
      .then((rows) => {
        if (active) setSessionRows(rows);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [open, allRuns]);

  // Desktop notifications on the transitions a person waits for.
  useEffect(
    () =>
      onRunTransition((run) => {
        if (
          run.status !== "completed" &&
          run.status !== "failed" &&
          run.status !== "awaiting_approval"
        ) {
          return;
        }
        const session = sessionsRef.current.find((item) => item.id === run.session_id);
        void window.openFridayDesktop?.notify?.(
          run.status === "awaiting_approval"
            ? "open Friday needs approval"
            : run.status === "completed"
              ? "open Friday task completed"
              : "open Friday task failed",
          session?.title ?? "Agent task",
        );
      }),
    [],
  );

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
        {variant === "toolbar" ? (
          <button
            className="icon-button task-center-toolbar"
            aria-label="Open Task Center"
            title="Task Center"
          >
            <ListTodo aria-hidden size={16} />
            {activeCount > 0 && <b>{activeCount}</b>}
          </button>
        ) : (
          <button className="task-center-trigger" aria-label="Open Task Center">
            <ListTodo aria-hidden size={15} />
            <span>Tasks</span>
            {activeCount > 0 && <b>{activeCount}</b>}
          </button>
        )}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className="task-center"
          side={variant === "toolbar" ? "bottom" : "top"}
          align="end"
          sideOffset={8}
        >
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
              // A run belongs to the mode its conversation was created in.
              // Collapsing anything-but-research to "coding" sent every chat
              // task to /coding/<id>, where the workbench would mount the
              // wrong loop for the transcript it was about to load.
              const mode =
                session?.mode === "research" || session?.mode === "chat" ? session.mode : "coding";
              return (
                <article key={run.id}>
                  <button
                    className="task-open"
                    onClick={() => navigate(`/${mode}/${run.session_id}`)}
                  >
                    <RunIcon status={run.status} />
                    <span>
                      <strong>{session?.title ?? "Agent task"}</strong>
                      <small title={formatAbsolute(run.started_at)}>
                        {friendlyStatus(run.status)} · {formatRelative(run.started_at)}
                      </small>
                    </span>
                  </button>
                  {ACTIVE.has(run.status) && (
                    <button
                      className="task-cancel"
                      onClick={() => void cancel(run)}
                      aria-label={`Cancel ${session?.title ?? "task"}`}
                    >
                      <CircleStop aria-hidden size={14} />
                    </button>
                  )}
                  <UsageDetails runId={run.id} />
                </article>
              );
            })}
            {!runs.length && (
              <div className="hub-empty">
                <strong>No agent tasks yet</strong>
                <span>Runs will appear here when you send a prompt.</span>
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

function RunIcon({ status }: { status: RunRecord["status"] }) {
  if (status === "completed") return <CheckCircle2 className="task-ok" aria-hidden size={15} />;
  if (status === "failed") return <XCircle className="task-error" aria-hidden size={15} />;
  if (status === "cancelled") return <CircleStop aria-hidden size={15} />;
  if (ACTIVE.has(status)) return <Loader2 className="task-running" aria-hidden size={15} />;
  return <Clock3 aria-hidden size={15} />;
}

function friendlyStatus(status: string): string {
  return status.replace(/_/g, " ");
}
