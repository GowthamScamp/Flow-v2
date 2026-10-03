import { useEffect, useMemo, useState } from "react";
import { Check, Pencil, Search, Trash2, X } from "lucide-react";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { useSession } from "../store/session";
import { useSessionActions } from "./useSessionActions";
import { useFocusOnMount } from "../hooks/useFocusOnMount";

/** Searchable, resumable conversation history with safe inline actions. */
export function SessionList({
  expanded = true,
  mode,
  onOpenSession,
  onSessionDeleted,
}: {
  expanded?: boolean;
  mode?: "coding" | "research" | "chat";
  onOpenSession?: (id: string) => void;
  /**
   * Called after a conversation is deleted. The workbench uses this to leave a
   * route that no longer resolves — without it, deleting the conversation you
   * are reading leaves the URL pointing at a deleted session, so the transcript
   * stays on screen and a reload fails to load it.
   */
  onSessionDeleted?: (id: string) => void;
}) {
  const [rows, setRows] = useState<SessionSummary[]>([]);
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const focusRename = useFocusOnMount<HTMLInputElement>();
  const [status, setStatus] = useState("");
  const [activeSessionIds, setActiveSessionIds] = useState<Set<string>>(new Set());
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const resume = useSession((state) => state.resumeSession);
  const { rename, remove: removeSession, error: actionError } = useSessionActions(refresh);

  async function refresh() {
    try {
      const [sessions, runs] = await Promise.all([backend.sessions(), backend.runs()]);
      setRows(sessions);
      setActiveSessionIds(
        new Set(
          runs
            .filter((run) =>
              [
                "queued",
                "running",
                "planning",
                "executing",
                "verifying",
                "awaiting_approval",
              ].includes(run.status),
            )
            .map((run) => run.session_id),
        ),
      );
      setStatus("");
    } catch (error) {
      setRows([]);
      setStatus(error instanceof Error ? error.message : "Could not load conversation history.");
    }
  }

  // Also on every busy edge: a run starting names a new conversation and a run
  // finishing changes its message count, and waiting for the next poll left
  // the row reading "(untitled) · 0 msg" beside a finished answer.
  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 3_000);
    return () => window.clearInterval(timer);
  }, [sessionId, busy]);

  const groups = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    const byMode = mode ? rows.filter((row) => row.mode === mode) : rows;
    const filtered = normalized
      ? byMode.filter((row) => `${row.title} ${row.mode}`.toLowerCase().includes(normalized))
      : byMode;
    const result = new Map<string, SessionSummary[]>();
    for (const row of filtered) {
      const bucket = sessionBucket(row.updated_at);
      result.set(bucket, [...(result.get(bucket) ?? []), row]);
    }
    return [...result.entries()];
  }, [mode, query, rows]);

  function beginRename(row: SessionSummary) {
    setEditing(row.id);
    setTitle(row.title === "(untitled)" ? "" : row.title);
  }

  async function saveRename(row: SessionSummary) {
    if (await rename(row, title)) setEditing(null);
  }

  async function remove(row: SessionSummary) {
    if (!(await removeSession(row))) return;
    if (row.id === sessionId) resume(null);
    onSessionDeleted?.(row.id);
  }

  if (!expanded) return null;

  return (
    <div className="session-list">
      <div className="session-search-dock">
        <label className="session-search">
          <Search aria-hidden size={13} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Search conversations"
            aria-label="Search conversations"
          />
        </label>
      </div>

      <div className="session-groups">
        {groups.map(([group, sessions]) => (
          <section key={group}>
            <header>{group}</header>
            {sessions.map((row) => (
              <div
                key={row.id}
                className={`session-row ${row.id === sessionId ? "active" : ""} ${activeSessionIds.has(row.id) ? "running" : ""}`}
              >
                {editing === row.id ? (
                  <form
                    className="session-rename"
                    onSubmit={(event) => {
                      event.preventDefault();
                      void saveRename(row);
                    }}
                  >
                    <input
                      ref={focusRename}
                      maxLength={200}
                      value={title}
                      onChange={(event) => setTitle(event.target.value)}
                      aria-label="Conversation title"
                    />
                    <button type="submit" disabled={!title.trim()} aria-label="Save title">
                      <Check aria-hidden size={12} />
                    </button>
                    <button
                      type="button"
                      onClick={() => setEditing(null)}
                      aria-label="Cancel rename"
                    >
                      <X aria-hidden size={12} />
                    </button>
                  </form>
                ) : (
                  <>
                    <button
                      className="session-open"
                      onClick={() => {
                        if (busy || row.requires_rebind) return;
                        if (onOpenSession) {
                          onOpenSession(row.id);
                        } else {
                          resume(row.id);
                        }
                      }}
                      disabled={busy || row.requires_rebind}
                      title={
                        row.requires_rebind
                          ? "This legacy session must be rebound to a provider and workspace."
                          : row.title
                      }
                    >
                      <strong>{row.title}</strong>
                      <small>
                        {/* The mode a conversation was created in, shown as a
                            badge because it can never be changed in place. */}
                        <span
                          className={`mode-badge ${
                            row.mode === "research" ? "research" : row.mode === "chat" ? "chat" : ""
                          }`}
                        >
                          {row.mode === "research"
                            ? "research"
                            : row.mode === "chat"
                              ? "chat"
                              : "code"}
                        </span>
                        {row.message_count} msg
                        {activeSessionIds.has(row.id) ? " · running" : ""}
                        {row.requires_rebind ? " · rebind required" : ""}
                      </small>
                    </button>
                    <div className="session-actions">
                      <button onClick={() => beginRename(row)} aria-label={`Rename ${row.title}`}>
                        <Pencil aria-hidden size={11} />
                      </button>
                      <button
                        onClick={() => void remove(row)}
                        disabled={busy && row.id === sessionId}
                        aria-label={`Delete ${row.title}`}
                      >
                        <Trash2 aria-hidden size={11} />
                      </button>
                    </div>
                  </>
                )}
              </div>
            ))}
          </section>
        ))}
        {!groups.length && (
          <p className="empty-sidebar">
            {query ? "No conversations match this search." : "No past sessions."}
          </p>
        )}
      </div>
      {(status || actionError) && (
        <p className="session-status" role="status">
          {status || actionError}
        </p>
      )}
    </div>
  );
}

function sessionBucket(timestampSeconds: number): string {
  const date = new Date(timestampSeconds * 1_000);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const value = new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((today - value) / 86_400_000);
  if (days <= 0) return "Today";
  if (days === 1) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  if (date.getFullYear() === now.getFullYear()) {
    return date.toLocaleDateString(undefined, { month: "long" });
  }
  return date.getFullYear().toString();
}
