import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import { backend } from "../../api/client";
import { useApp } from "../../store/app";
import { ErrorState, Skeleton } from "../ui/StateViews";

type AuditEntry = Record<string, unknown>;

/** How many of the newest records are read. */
const LIMIT = 200;

export function AuditSection() {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const auditOn = useApp((state) => state.bootstrap?.settings.privacy?.audit_enabled !== false);
  const [titles, setTitles] = useState<ReadonlyMap<string, string>>(new Map());

  useEffect(() => {
    let cancelled = false;
    setError("");
    void backend
      .audit(LIMIT)
      .then((value) => {
        if (!cancelled) setEntries(value.entries);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;
        setError(reason instanceof Error ? reason.message : String(reason));
      });
    // The start-up list holds only the newest 50, so an older task's actions
    // had no name beside them. Without names the log still reads.
    void backend
      .sessions()
      .then((rows) => {
        if (!cancelled) setTitles(new Map(rows.map((row) => [row.id, row.title])));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [attempt]);

  const normalized = query.trim().toLowerCase();
  const filtered = useMemo(
    () =>
      (entries ?? []).filter((item) => {
        if (!normalized) return true;
        const title = typeof item.session_id === "string" ? titles.get(item.session_id) : "";
        return `${title ?? ""} ${JSON.stringify(item)}`.toLowerCase().includes(normalized);
      }),
    [entries, normalized, titles],
  );

  return (
    <div className="settings-stack">
      <label className="session-search audit-filter">
        <Search aria-hidden size={14} />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Filter audited actions"
          aria-label="Filter audited actions"
        />
      </label>
      {!auditOn && (
        <p className="settings-hint">
          The audit log is switched off in Privacy &amp; retention, so nothing new is added.
        </p>
      )}
      {error ? (
        <ErrorState
          title="The audit log could not be read"
          detail={error}
          onRetry={() => setAttempt((value) => value + 1)}
        />
      ) : entries === null ? (
        <Skeleton rows={4} label="Loading the audit log" />
      ) : filtered.length ? (
        <div>
          {filtered.map((item, index) => {
            const session =
              typeof item.session_id === "string" ? titles.get(item.session_id) : undefined;
            const outcome = auditOutcome(item);
            return (
              // `ts` alone collides: a tool call and its result are often
              // written within the same clock tick.
              <details className="audit-entry" key={`${String(item.ts)}:${index}`}>
                <summary>
                  <span className="audit-line">
                    <strong>{describeAuditEntry(item)}</strong>
                    {outcome && (
                      <em className={`audit-outcome ${outcome.tone}`}>{outcome.label}</em>
                    )}
                  </span>
                  <small>
                    {Number(item.ts)
                      ? new Date(Number(item.ts) * 1000).toLocaleString()
                      : "unknown time"}
                    {session ? ` · ${session}` : ""}
                  </small>
                </summary>
                <pre>{JSON.stringify(item, null, 2)}</pre>
              </details>
            );
          })}
          {entries.length >= LIMIT && (
            <p className="settings-hint">These are the newest {LIMIT} actions.</p>
          )}
        </div>
      ) : (
        <p className="empty-sidebar">
          {query ? "No audited actions match this filter." : "No audited actions yet."}
        </p>
      )}
    </div>
  );
}

/**
 * One readable line per record.
 *
 * The log listed only the event name and a timestamp -- a column of
 * "tool_call" rows that could not answer the only question an audit log is
 * for: what did the agent actually do? Every record already carries the tool,
 * its arguments, the approval summary, or the error; this surfaces them.
 */
export function describeAuditEntry(item: AuditEntry): string {
  const event = String(item.event ?? "event");
  const tool = typeof item.tool === "string" ? item.tool : null;
  switch (event) {
    case "tool_call": {
      const target = auditTarget(item.args);
      return `${tool ?? "Tool"}${target ? ` · ${target}` : ""}`;
    }
    case "tool_result":
      return `${tool ?? "Tool"} result`;
    case "approval":
      return String(item.summary ?? item.kind ?? "Approval");
    case "turn_start":
      return `Turn started${typeof item.mode === "string" ? ` · ${modeName(item.mode)}` : ""}`;
    case "turn_end":
      return item.stopped === true ? "Turn stopped" : "Turn finished";
    case "retry":
      return `Provider retry${item.attempt ? ` ${String(item.attempt)}` : ""}`;
    case "error":
      return `Error · ${String(item.message ?? "")}`.slice(0, 200);
    case "memory_degraded":
      return `Semantic memory unavailable${item.phase ? ` (${String(item.phase)})` : ""}`;
    default:
      return event.replace(/_/g, " ");
  }
}

/** The mode a turn ran in, as the app names it. */
function modeName(mode: string): string {
  if (mode === "coding") return "Code";
  return mode === "research" ? "Research" : "Work";
}

function auditOutcome(item: AuditEntry): { label: string; tone: string } | null {
  if (item.event === "tool_result") {
    return item.ok === false ? { label: "failed", tone: "bad" } : { label: "ok", tone: "good" };
  }
  if (item.event === "approval") {
    if (item.approved === false) return { label: "rejected", tone: "bad" };
    return { label: item.edited === true ? "approved, edited" : "approved", tone: "good" };
  }
  return null;
}

/** The argument that says what a call touched: a path, URL, query, or command. */
function auditTarget(args: unknown): string | null {
  if (!args || typeof args !== "object") return null;
  const record = args as Record<string, unknown>;
  for (const key of ["file_path", "path", "url", "query", "command", "action"]) {
    const value = record[key];
    if (typeof value === "string" && value.trim()) return value.trim().slice(0, 160);
  }
  return null;
}
