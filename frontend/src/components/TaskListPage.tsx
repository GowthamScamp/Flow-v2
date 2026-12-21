import { FlaskConical, Search, Trash2, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { appModeOf, ITEM_NOUN, NEW_ITEM_LABEL, type AppMode } from "../lib/modeMemory";
import { formatAbsolute, formatRelative, plural } from "../lib/time";
import { SessionEntry } from "./SessionEntry";
import { useSessionActions } from "./useSessionActions";
import { Tip } from "./Tip";

/**
 * Every task in Work (or session in Code), opened from the sidebar's
 * "All tasks". The sidebar's Recents is for getting back to what you were
 * doing; this page is for finding something older and for tidying up: search,
 * select, and delete many at once.
 *
 * It takes the main area the way a project's page does (`?view=tasks`), so
 * the task on screen keeps its connection underneath and closing this page
 * returns to it.
 */
export function TaskListPage({
  bootstrap,
  mode,
  onOpenSession,
  onNewConversation,
  onClose,
}: {
  bootstrap: Bootstrap;
  mode: AppMode;
  onOpenSession: (id: string) => void;
  onNewConversation: () => void;
  onClose: () => void;
}) {
  const refresh = useApp((state) => state.refresh);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleting, setDeleting] = useState(false);
  const { removeMany, error: bulkError } = useSessionActions(refresh);
  const noun = ITEM_NOUN[mode];
  useEffect(() => {
    void refresh();
  }, [refresh]);
  const sessions = useMemo(
    () =>
      bootstrap.sessions.filter(
        (item) =>
          // A 2.x chat or research conversation is one of Work's tasks.
          appModeOf(item.mode) === mode &&
          (!query.trim() || item.title.toLowerCase().includes(query.trim().toLowerCase())),
      ),
    [bootstrap.sessions, mode, query],
  );

  // Everything the user can act on is the selection intersected with what the
  // filter currently shows. `selected` deliberately keeps ids the filter hides
  // -- clearing the query brings them back -- but counting or deleting them
  // would promise one thing and do another.
  const visibleSelected = useMemo(
    () => sessions.filter((item) => selected.has(item.id)),
    [sessions, selected],
  );
  const allSelected = sessions.length > 0 && visibleSelected.length === sessions.length;

  function toggleSelected(id: string) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  /** Deselect the filtered rows, leaving selections outside the filter alone. */
  function clearVisible() {
    setSelected((current) => {
      const next = new Set(current);
      for (const item of sessions) next.delete(item.id);
      return next;
    });
  }

  /** Select or clear the filtered rows, leaving selections outside it alone. */
  function toggleAllVisible() {
    setSelected((current) => {
      const next = new Set(current);
      for (const item of sessions) {
        if (allSelected) next.delete(item.id);
        else next.add(item.id);
      }
      return next;
    });
  }

  async function deleteSelected() {
    const chosen = visibleSelected;
    if (!chosen.length) return;
    setDeleting(true);
    try {
      const removed = await removeMany(chosen);
      if (!removed) return;
      // On a clean run, drop what went. On a partial failure keep the batch
      // selected so a retry needs no reselecting -- `removeMany` has already
      // refreshed, so the rows that did go are gone from `sessions`. Always a
      // new Set: handing React the same reference back is a no-op.
      setSelected((current) => {
        const next = new Set(current);
        if (removed === chosen.length) {
          for (const item of chosen) next.delete(item.id);
        }
        return next;
      });
    } finally {
      setDeleting(false);
    }
  }

  return (
    <section className="task-list-page" aria-labelledby="task-list-title">
      <header className="task-list-head">
        <h1 id="task-list-title">{mode === "coding" ? "All sessions" : "All tasks"}</h1>
        <button className="secondary-action" onClick={onNewConversation}>
          {NEW_ITEM_LABEL[mode]}
        </button>
        <Tip label="Close">
          <button className="icon-button" onClick={onClose} aria-label={`Close all ${noun.many}`}>
            <X aria-hidden size={16} />
          </button>
        </Tip>
      </header>

      <div className="task-list-tools">
        <label className="task-list-search">
          <Search aria-hidden size={14} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={`Search ${noun.many}`}
            aria-label={`Search ${noun.many}`}
          />
        </label>
        {sessions.length > 0 && (
          <label className="select-all">
            <input
              type="checkbox"
              checked={allSelected}
              ref={(node) => {
                // Some but not all: neither checked nor unchecked describes it,
                // and clicking must extend the selection rather than drop it.
                if (node) node.indeterminate = visibleSelected.length > 0 && !allSelected;
              }}
              onChange={toggleAllVisible}
              aria-label={`Select all ${noun.many}`}
            />
            Select all
          </label>
        )}
      </div>

      {visibleSelected.length > 0 && (
        <div className="bulk-bar" role="status">
          <strong>{visibleSelected.length} selected</strong>
          <button className="quiet-action" onClick={clearVisible}>
            Clear
          </button>
          <button
            className="confirm-danger"
            disabled={deleting}
            onClick={() => void deleteSelected()}
          >
            <Trash2 aria-hidden size={13} />
            {deleting ? "Deleting…" : "Delete selected"}
          </button>
        </div>
      )}
      {bulkError && (
        <p className="session-status" role="status">
          {bulkError}
        </p>
      )}

      {sessions.length ? (
        <div className="task-list-rows">
          {sessions.map((session) => (
            <SessionEntry
              key={session.id}
              session={session}
              subtitle={
                <>
                  {/* Said here, not as a mark before the title, so every
                      title starts at the same edge. */}
                  {session.mode === "research" && (
                    <>
                      <FlaskConical aria-hidden className="task-list-mark" size={11} />
                      Research ·{" "}
                    </>
                  )}
                  {plural(session.message_count, "message")} ·{" "}
                  <time title={formatAbsolute(session.updated_at)}>
                    {formatRelative(session.updated_at)}
                  </time>
                  {session.requires_rebind ? " · rebind required" : ""}
                </>
              }
              onOpen={() => onOpenSession(session.id)}
              onChanged={refresh}
              selected={selected.has(session.id)}
              onToggleSelected={() => toggleSelected(session.id)}
            />
          ))}
        </div>
      ) : (
        <div className="hub-empty">
          <strong>{query ? `No matching ${noun.many}` : `No saved ${noun.many}`}</strong>
          <span>{`Start one with ${NEW_ITEM_LABEL[mode]}.`}</span>
        </div>
      )}
    </section>
  );
}
