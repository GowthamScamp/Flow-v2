import { FlaskConical, Search, Trash2, X } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { useApp } from "../store/app";
import { useRuns } from "../store/runs";
import { useTaskLists } from "../store/taskLists";
import { appModeOf, ITEM_NOUN, NEW_ITEM_LABEL, type AppMode } from "../lib/modeMemory";
import { formatAbsolute, formatRelative, plural } from "../lib/time";
import { SessionEntry } from "./SessionEntry";
import { useFocusOnceDrawn } from "./rowFocus";
import { useSessionActions } from "./useSessionActions";
import { Tip } from "./Tip";
import { ErrorState, Skeleton } from "./ui/StateViews";

/** Rows drawn at first, and added by each "Show more". */
const PAGE_SIZE = 200;

/**
 * Every task in Work (or session in Code), opened from the sidebar's
 * "All tasks". The sidebar's Recents is for getting back to what you were
 * doing; this page is for finding something older and for tidying up: search,
 * select, and delete many at once. So it loads every task there is: the
 * start-up snapshot holds only the newest 50, and anything older than those
 * could be neither seen nor deleted here.
 *
 * It takes the main area the way a project's page does (`?view=tasks`), so
 * the task on screen keeps its connection underneath and closing this page
 * returns to it.
 */
export function TaskListPage({
  mode,
  onOpenSession,
  onNewConversation,
  onClose,
  onDeleted,
  onOpenSettings,
}: {
  mode: AppMode;
  onOpenSession: (id: string) => void;
  onNewConversation: () => void;
  onClose: () => void;
  /** These went: the task under this page may be one of them. */
  onDeleted?: (ids: string[]) => void;
  /** Opens one section of Settings, for the line about how long tasks are kept. */
  onOpenSettings?: (section: string) => void;
}) {
  const refreshApp = useApp((state) => state.refresh);
  const keptDays = useApp((state) => state.bootstrap?.settings.privacy.history_retention_days);
  const runRevision = useRuns((state) => state.revision);
  const listsRevision = useTaskLists((state) => state.revision);
  const [rows, setRows] = useState<SessionSummary[] | null>(null);
  const [loadError, setLoadError] = useState("");
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [deleting, setDeleting] = useState(false);
  const noun = ITEM_NOUN[mode];
  const searchField = useRef<HTMLInputElement>(null);
  const selectionBar = useRef<HTMLDivElement>(null);
  const focusOnceDrawn = useFocusOnceDrawn();
  const latestLoad = useRef(0);
  const load = useCallback(async () => {
    const request = ++latestLoad.current;
    try {
      const next = await backend.allSessions(mode);
      if (request !== latestLoad.current) return;
      setRows(next);
      setLoadError("");
    } catch (cause) {
      if (request !== latestLoad.current) return;
      setLoadError(cause instanceof Error ? cause.message : String(cause));
    }
  }, [mode]);
  // When it opens, whenever a run starts or ends (titles and counts move), and
  // when a task was deleted or brought back from another list.
  useEffect(() => {
    void load();
  }, [load, runRevision, listsRevision]);
  /** After a rename or a delete: this list, and what the rest of the app shows. */
  const changed = useCallback(async () => {
    await Promise.all([load(), refreshApp()]);
  }, [load, refreshApp]);
  const { removeMany, error: bulkError } = useSessionActions(changed, onDeleted);
  const sessions = useMemo(() => {
    const wanted = query.trim().toLowerCase();
    return (rows ?? []).filter(
      (item) =>
        // A 2.x chat or research conversation is one of Work's tasks.
        appModeOf(item.mode) === mode && (!wanted || item.title.toLowerCase().includes(wanted)),
    );
  }, [rows, mode, query]);
  useEffect(() => setLimit(PAGE_SIZE), [mode, query]);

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
    // The question gives the focus back to where it was: the bar, not the
    // button that deletes.
    selectionBar.current?.focus();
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
      // The bar is gone when all of them went, and still there to try again
      // when the question was answered with no or some could not be deleted.
      focusOnceDrawn(() => selectionBar.current ?? searchField.current);
    }
  }

  return (
    <section
      className="task-list-page"
      aria-labelledby="task-list-title"
      tabIndex={-1}
      data-row-list
    >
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
      {/* Said where the tasks are: they go by themselves, and nothing else on
          this page tells. */}
      {keptDays ? (
        <p className="task-list-kept">
          {mode === "coding" ? "Sessions" : "Tasks"} not used for {plural(keptDays, "day")} are
          deleted, unless you pin them.
          {onOpenSettings && (
            <button type="button" onClick={() => onOpenSettings("privacy")}>
              Change this
            </button>
          )}
        </p>
      ) : null}

      <div className="task-list-tools">
        <label className="task-list-search">
          <Search aria-hidden size={14} />
          <input
            ref={searchField}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key !== "Escape" || !query) return;
              event.preventDefault();
              setQuery("");
            }}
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
        <div ref={selectionBar} className="bulk-bar" role="status" tabIndex={-1}>
          <strong>{visibleSelected.length} selected</strong>
          <button
            className="quiet-action"
            onClick={() => {
              clearVisible();
              focusOnceDrawn(() => searchField.current);
            }}
          >
            Clear
          </button>
          <button
            data-no-repeat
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

      {rows === null ? (
        loadError ? (
          <ErrorState
            title={`Could not load your ${noun.many}`}
            detail={loadError}
            onRetry={() => void load()}
          />
        ) : (
          <Skeleton rows={6} label={`Loading ${noun.many}`} />
        )
      ) : sessions.length ? (
        <div className="task-list-rows">
          {sessions.slice(0, limit).map((session) => (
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
                </>
              }
              onOpen={() => onOpenSession(session.id)}
              onChanged={changed}
              onDeleted={onDeleted}
              selected={selected.has(session.id)}
              onToggleSelected={() => toggleSelected(session.id)}
            />
          ))}
          {sessions.length > limit && (
            <button className="session-more" onClick={() => setLimit((value) => value + PAGE_SIZE)}>
              Show {Math.min(PAGE_SIZE, sessions.length - limit)} more of {sessions.length - limit}
            </button>
          )}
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
