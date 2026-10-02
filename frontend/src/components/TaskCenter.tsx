import * as Popover from "@radix-ui/react-popover";
import { CheckCircle2, CircleStop, Clock3, Loader2, ListTodo, XCircle } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "../app/navigation";
import { backend } from "../api/client";
import type { RunRecord, SessionSummary } from "../api/types";

const ACTIVE = new Set([
  "queued",
  "planning",
  "executing",
  "verifying",
  "awaiting_approval",
  "running",
]);

/**
 * Poll cadence. A run in flight changes state in seconds and the badge has to
 * keep up; an idle app changes nothing at all, and polling it twice a second
 * costs battery and buries real activity in the backend log.
 */
const ACTIVE_POLL_MS = 2_000;
const IDLE_POLL_MS = 15_000;

/**
 * `floating` is the corner button used on the hub screens. Inside a
 * conversation that corner belongs to the composer -- the floating button sat
 * on top of Send in any window narrower than about 1,100px -- so the workbench
 * mounts the `toolbar` variant in its top bar instead. Only one is mounted at a
 * time, so there is still exactly one poller.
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
  const [runs, setRuns] = useState<RunRecord[]>([]);
  const [sessionRows, setSessionRows] = useState(sessions);
  const [status, setStatus] = useState("");
  const previousStatuses = useRef<Map<string, string> | null>(null);
  // Read inside the polling loop rather than closed over, so changing cadence
  // never means tearing down and rebuilding the timer.
  const openRef = useRef(open);
  openRef.current = open;
  const sessionsRef = useRef(sessionRows);
  sessionsRef.current = sessionRows;
  // Lets the effect below reach the running poll loop without restarting it.
  const pollNow = useRef<() => void>(() => {});

  useEffect(() => {
    let mounted = true;
    let timer = 0;

    async function refresh() {
      try {
        const rows = await backend.runs();
        if (!mounted) return;

        // Titles are the only thing the session list contributes here, and the
        // set rarely changes — so fetch it when the panel is actually being
        // read, or when a run names a session we cannot label yet.
        const known = new Set(sessionsRef.current.map((item) => item.id));
        const needsTitles = rows.some((run) => !known.has(run.session_id));
        const latestSessions =
          openRef.current || needsTitles
            ? await backend.sessions()
            : sessionsRef.current;
        if (!mounted) return;

        const previous = previousStatuses.current;
        if (previous) {
          for (const run of rows) {
            const before = previous.get(run.id);
            if (!before || before === run.status) continue;
            if (
              run.status === "completed" ||
              run.status === "failed" ||
              run.status === "awaiting_approval"
            ) {
              const session = latestSessions.find(
                (item) => item.id === run.session_id
              );
              void window.openFridayDesktop?.notify?.(
                run.status === "awaiting_approval"
                  ? "open Friday needs approval"
                  : run.status === "completed"
                    ? "open Friday task completed"
                    : "open Friday task failed",
                session?.title ?? "Agent task"
              );
            }
          }
        }
        previousStatuses.current = new Map(
          rows.map((run) => [run.id, run.status])
        );
        setRuns(rows.slice(0, 30));
        setSessionRows(latestSessions);
        setStatus("");
        return rows;
      } catch (error) {
        if (mounted) {
          setStatus(error instanceof Error ? error.message : String(error));
        }
      }
    }

    async function tick() {
      const rows = await refresh();
      if (!mounted) return;
      const busy = rows?.some((run) => ACTIVE.has(run.status)) ?? false;
      timer = window.setTimeout(
        () => void tick(),
        busy || openRef.current ? ACTIVE_POLL_MS : IDLE_POLL_MS
      );
    }

    function onVisibility() {
      window.clearTimeout(timer);
      // A hidden window has no badge to keep fresh and no notification the user
      // is in a position to read, so stop entirely — then catch up at once on
      // the way back, so what they see on return is never stale.
      if (!document.hidden) void tick();
    }

    pollNow.current = () => {
      window.clearTimeout(timer);
      if (!document.hidden) void tick();
    };

    if (!document.hidden) void tick();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      mounted = false;
      pollNow.current = () => {};
      window.clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  useEffect(() => {
    // Opening the panel switches to the fast cadence, but the pending wake-up
    // was scheduled at the idle one — so the list would sit up to 15s stale in
    // front of someone actively looking at it. Refresh on open instead.
    if (open) pollNow.current();
  }, [open]);

  const sessionsById = useMemo(
    () => new Map(sessionRows.map((session) => [session.id, session])),
    [sessionRows]
  );
  const activeCount = runs.filter((run) => ACTIVE.has(run.status)).length;

  async function cancel(run: RunRecord) {
    try {
      await backend.cancelRun(run.id);
      setRuns((rows) =>
        rows.map((item) =>
          item.id === run.id ? { ...item, status: "cancelled" } : item
        )
      );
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
                session?.mode === "research" || session?.mode === "chat"
                  ? session.mode
                  : "coding";
              return (
                <article key={run.id}>
                  <button
                    className="task-open"
                    onClick={() => navigate(`/${mode}/${run.session_id}`)}
                  >
                    <RunIcon status={run.status} />
                    <span>
                      <strong>{session?.title ?? "Agent task"}</strong>
                      <small>
                        {friendlyStatus(run.status)} · {formatAge(run.started_at)}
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
          {status && <p className="inline-status error">{status}</p>}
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

function formatAge(timestamp: number): string {
  const seconds = Math.max(0, Math.floor(Date.now() / 1_000 - timestamp));
  if (seconds < 60) return `${seconds}s ago`;
  if (seconds < 3_600) return `${Math.floor(seconds / 60)}m ago`;
  return `${Math.floor(seconds / 3_600)}h ago`;
}
