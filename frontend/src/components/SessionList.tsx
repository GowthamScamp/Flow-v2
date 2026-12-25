import { useEffect, useMemo, useRef, useState } from "react";
import * as Popover from "@radix-ui/react-popover";
import {
  Check,
  Ellipsis,
  FlaskConical,
  FolderClosed,
  FolderInput,
  Pencil,
  Pin,
  PinOff,
  Search,
  Trash2,
  X,
} from "lucide-react";
import type { SearchResult, SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { isPlaceholderTitle } from "../lib/sessionTitle";
import { appModeOf, ITEM_NOUN, NEW_ITEM_LABEL, type AppMode } from "../lib/modeMemory";
import { formatAbsolute, plural } from "../lib/time";
import { useProjects } from "../store/projects";
import { useRunPolling, useRuns } from "../store/runs";
import { TASK_STATE_LABEL, taskStates, type TaskState } from "../lib/runStatus";
import { useSession } from "../store/session";
import { useTaskLists } from "../store/taskLists";
import { toast } from "../store/toasts";
import { afterRowGoes, useFocusOnceDrawn } from "./rowFocus";
import { useSessionActions } from "./useSessionActions";
import { useFocusOnMount } from "../hooks/useFocusOnMount";
import { EmptyState, ErrorState, Skeleton } from "./ui/StateViews";

/** Searchable, resumable conversation history with safe inline actions. */
export function SessionList({
  expanded = true,
  mode,
  onOpenSession,
  onSessionDeleted,
  workspace,
  query: controlledQuery,
  excludeProjects = false,
  heading,
}: {
  expanded?: boolean;
  /** The search, when the sidebar owns the field; this list then has none. */
  query?: string;
  /** Leave out conversations that live in a project (they are listed there). */
  excludeProjects?: boolean;
  /** A heading above the list ("Recents"). */
  heading?: string;
  /** Only this mode's items; Work lists 2.x chat and research conversations too. */
  mode?: AppMode;
  /** Offer a filter to this workspace's conversations (coding). */
  workspace?: { id: string; name: string };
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
  /** "tasks" in Work, "sessions" in Code; both when the list is not one mode's. */
  const noun = mode ? ITEM_NOUN[mode] : { one: "item", many: "tasks and sessions" };
  const [ownQuery, setQuery] = useState("");
  const query = controlledQuery ?? ownQuery;
  const projectRevision = useProjects((state) => state.revision);
  const projects = useProjects((state) => state.projects);
  const projectNames = useMemo(
    () => new Map((projects ?? []).map((project) => [project.id, project.name])),
    [projects],
  );
  const [editing, setEditing] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const focusRename = useFocusOnMount<HTMLInputElement>();
  const listRef = useRef<HTMLDivElement>(null);
  const focusOnceDrawn = useFocusOnceDrawn();
  const [status, setStatus] = useState("");
  const [loaded, setLoaded] = useState(false);
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const resume = useSession((state) => state.resumeSession);
  const titleRevision = useSession((state) => state.titleRevision);
  const listsRevision = useTaskLists((state) => state.revision);
  const {
    rename,
    remove: removeSession,
    togglePin,
    error: actionError,
  } = useSessionActions(refresh);
  // Full-text results (titles and message text) while a query is typed.
  const [hits, setHits] = useState<SearchResult[] | null>(null);
  const [thisWorkspace, setThisWorkspace] = useState(true);
  const [searching, setSearching] = useState(false);
  // Rendering is bounded: a long history shows its newest conversations and a
  // button for the rest, so the sidebar never mounts thousands of rows.
  const [limit, setLimit] = useState(PAGE_SIZE);
  // One shared `/runs` poller serves this list and the Task Center.
  useRunPolling();
  const runs = useRuns((state) => state.runs);
  const runRevision = useRuns((state) => state.revision);
  const pollRuns = useRuns((state) => state.pollNow);
  // Needs you, Working, or how the latest run ended (UX.md §3).
  const states = useMemo(() => taskStates(runs), [runs]);
  // The ids that sort to the top of Today, as a value that only changes when
  // the set does, so a poll that changes nothing does not regroup the list.
  const needsYouKey = useMemo(
    () =>
      [...states]
        .filter(([, state]) => state === "needs-you")
        .map(([id]) => id)
        .sort()
        .join(" "),
    [states],
  );
  const needsYouIds = useMemo(
    () => new Set(needsYouKey ? needsYouKey.split(" ") : []),
    [needsYouKey],
  );

  async function refresh() {
    try {
      setRows(await backend.sessions(excludeProjects ? { inProject: false } : {}));
      setStatus("");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : `Could not load your ${noun.many}.`);
    } finally {
      setLoaded(true);
    }
  }

  // On every busy edge and every run state change: a run starting names a new
  // conversation and a run finishing changes its message count, and waiting
  // for a fixed timer left the row reading "(untitled) · 0 messages" beside a
  // finished answer.
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  useEffect(() => {
    void refreshRef.current();
    pollRuns();
  }, [sessionId, busy, runRevision, pollRuns, titleRevision, projectRevision, listsRevision]);

  useEffect(() => {
    const text = query.trim();
    if (text.length < 2) {
      setHits(null);
      setSearching(false);
      return;
    }
    let current = true;
    setSearching(true);
    const timer = window.setTimeout(() => {
      // The server stores Work's tasks under two names (chat, research), so
      // Work searches everything and keeps its own here.
      void backend
        .searchConversations(text, mode === "coding" ? "coding" : undefined)
        .then((results) => {
          if (current) {
            setHits(mode ? results.filter((hit) => appModeOf(hit.mode) === mode) : results);
          }
        })
        .catch(() => {
          // Fall back to the title filter below rather than an empty list.
          if (current) setHits(null);
        })
        .finally(() => {
          if (current) setSearching(false);
        });
    }, 250);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [query, mode]);

  const groups = useMemo(() => {
    const normalized = query.trim().toLowerCase();
    const inMode = mode ? rows.filter((row) => appModeOf(row.mode) === mode) : rows;
    const byMode =
      workspace && thisWorkspace
        ? inMode.filter((row) => row.workspace_profile_id === workspace.id)
        : inMode;
    const filtered = normalized
      ? byMode.filter((row) => `${row.title} ${row.mode}`.toLowerCase().includes(normalized))
      : byMode;
    const result = new Map<string, SessionSummary[]>();
    // Pinned conversations lead, whatever their age.
    const pinned = filtered.filter((row) => row.pinned);
    if (pinned.length) result.set("Pinned", pinned);
    for (const row of filtered) {
      if (row.pinned) continue;
      const bucket = sessionBucket(row.updated_at);
      result.set(bucket, [...(result.get(bucket) ?? []), row]);
    }
    // A task waiting on you leads Today, so it is never below the fold of a
    // busy day. The sort is stable: the rest keep their order.
    const today = result.get("Today");
    if (today) {
      const rank = (row: SessionSummary) => (needsYouIds.has(row.id) ? 0 : 1);
      result.set(
        "Today",
        [...today].sort((a, b) => rank(a) - rank(b)),
      );
    }
    return [...result.entries()];
  }, [mode, needsYouIds, query, rows, thisWorkspace, workspace]);

  useEffect(() => setLimit(PAGE_SIZE), [mode, query, thisWorkspace]);
  const total = groups.reduce((sum, [, sessions]) => sum + sessions.length, 0);
  const visibleGroups = useMemo(() => {
    let remaining = limit;
    const shown: [string, SessionSummary[]][] = [];
    for (const [group, sessions] of groups) {
      if (remaining <= 0) break;
      shown.push([group, sessions.slice(0, remaining)]);
      remaining -= sessions.length;
    }
    return shown;
  }, [groups, limit]);

  function beginRename(row: SessionSummary) {
    setEditing(row.id);
    setTitle(isPlaceholderTitle(row.title) ? "" : row.title);
  }

  /** A row's own button, where the row is now: pinning moves it to another group. */
  function focusRowButton(row: SessionSummary, action: "rename" | "pin") {
    focusOnceDrawn(() =>
      [...(listRef.current?.querySelectorAll<HTMLElement>("[data-row]") ?? [])]
        .find((item) => item.dataset.row === row.id)
        ?.querySelector<HTMLElement>(`[data-row-action="${action}"]`),
    );
  }

  /** Close the field, and go back to the button that opened it. */
  function endRename(row: SessionSummary) {
    setEditing(null);
    focusRowButton(row, "rename");
  }

  async function saveRename(row: SessionSummary) {
    if (await rename(row, title)) endRename(row);
  }

  async function pin(row: SessionSummary) {
    if (await togglePin(row)) focusRowButton(row, "pin");
  }

  async function remove(row: SessionSummary, button: HTMLElement) {
    const moveOn = afterRowGoes(button);
    if (!(await removeSession(row))) return;
    if (row.id === sessionId) resume(null);
    onSessionDeleted?.(row.id);
    moveOn();
  }

  if (!expanded) return null;

  return (
    <div
      ref={listRef}
      className="session-list"
      role="group"
      aria-label={heading ?? noun.many}
      tabIndex={-1}
      data-row-list
    >
      {controlledQuery === undefined && (
        <div className="session-search-dock">
          <label className="session-search">
            <Search aria-hidden size={13} />
            <input
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={`Search ${noun.many}`}
              aria-label={`Search ${noun.many}`}
            />
          </label>
        </div>
      )}
      {heading && hits === null && <h2 className="session-list-heading">{heading}</h2>}

      {workspace && (
        <div className="session-scope" role="group" aria-label={`Which ${noun.many} to list`}>
          <button aria-pressed={thisWorkspace} onClick={() => setThisWorkspace(true)}>
            {workspace.name}
          </button>
          <button aria-pressed={!thisWorkspace} onClick={() => setThisWorkspace(false)}>
            All workspaces
          </button>
        </div>
      )}

      <div className="session-groups">
        {hits !== null && (
          <section aria-label="Search results">
            <header>{searching ? "Searching…" : plural(hits.length, "match", "matches")}</header>
            {hits.map((hit) => (
              <div
                key={hit.session_id}
                className={`session-row session-hit ${hit.session_id === sessionId ? "active" : ""}`}
              >
                <button
                  className="session-open"
                  onClick={() => {
                    if (onOpenSession) onOpenSession(hit.session_id);
                    else resume(hit.session_id);
                  }}
                  title={`${hit.title} · ${formatAbsolute(hit.updated_at)}`}
                >
                  <strong>{hit.title}</strong>
                  {hit.project_id && projectNames.has(hit.project_id) && (
                    <small className="session-hit-project">
                      <FolderClosed aria-hidden size={11} />
                      in {projectNames.get(hit.project_id)}
                    </small>
                  )}
                  <small className="session-snippet">
                    {hit.snippet.map((segment, index) =>
                      segment.match ? (
                        <mark key={index}>{segment.text}</mark>
                      ) : (
                        <span key={index}>{segment.text}</span>
                      ),
                    )}
                  </small>
                </button>
              </div>
            ))}
          </section>
        )}
        {hits === null &&
          visibleGroups.map(([group, sessions]) => (
            <section key={group}>
              <header>{group}</header>
              {sessions.map((row) => (
                <div
                  key={row.id}
                  data-row={row.id}
                  tabIndex={-1}
                  role="group"
                  aria-label={row.title}
                  className={`session-row ${row.id === sessionId ? "active" : ""} ${states.get(row.id) === "working" || states.get(row.id) === "needs-you" ? "running" : ""}`}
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
                        onKeyDown={(event) => {
                          // Left alone, Escape would stop the run on screen.
                          if (event.key !== "Escape") return;
                          event.preventDefault();
                          endRename(row);
                        }}
                        aria-label="Title"
                      />
                      <button type="submit" disabled={!title.trim()} aria-label="Save title">
                        <Check aria-hidden size={12} />
                      </button>
                      <button
                        type="button"
                        onClick={() => endRename(row)}
                        aria-label="Cancel rename"
                      >
                        <X aria-hidden size={12} />
                      </button>
                    </form>
                  ) : (
                    <>
                      <button
                        className="session-open"
                        // Open while another one runs, too: its run carries on
                        // in the background, and its row says when it is done.
                        onClick={() => {
                          if (onOpenSession) onOpenSession(row.id);
                          else resume(row.id);
                        }}
                        title={`${row.title} · ${formatAbsolute(row.updated_at)}`}
                      >
                        <strong>
                          {/* Research is something a Work task does, so it is a
                              mark on the row, not a badge naming a mode: the
                              switch above the list already says which mode. */}
                          {row.mode === "research" && (
                            <FlaskConical
                              aria-label="Research"
                              className="session-research-mark"
                              size={12}
                            />
                          )}
                          <span>{row.title}</span>
                        </strong>
                        <RowStatus state={states.get(row.id)} />
                      </button>
                      <div className="session-actions">
                        <button
                          data-row-action="pin"
                          onClick={() => void pin(row)}
                          aria-label={row.pinned ? `Unpin ${row.title}` : `Pin ${row.title}`}
                          aria-pressed={Boolean(row.pinned)}
                        >
                          {row.pinned ? (
                            <PinOff aria-hidden size={11} />
                          ) : (
                            <Pin aria-hidden size={11} />
                          )}
                        </button>
                        <MoveToProject row={row} leavesList={excludeProjects} />
                        <button
                          data-row-action="rename"
                          onClick={() => beginRename(row)}
                          aria-label={`Rename ${row.title}`}
                        >
                          <Pencil aria-hidden size={11} />
                        </button>
                        <button
                          data-row-action="delete"
                          onClick={(event) => void remove(row, event.currentTarget)}
                          disabled={busy && row.id === sessionId}
                          aria-label={`Delete ${row.title}`}
                        >
                          <Trash2 aria-hidden size={11} />
                        </button>
                      </div>
                      {/* Stands for the four buttons until the row is pointed
                          at, tapped or focused (shell.css). Not a control. */}
                      <span className="session-row-more" aria-hidden>
                        <Ellipsis size={14} />
                      </span>
                    </>
                  )}
                </div>
              ))}
            </section>
          ))}
        {hits === null && total > limit && (
          <button className="session-more" onClick={() => setLimit((value) => value + PAGE_SIZE)}>
            Show {Math.min(PAGE_SIZE, total - limit)} more of {total - limit}
          </button>
        )}
        {!loaded && <Skeleton rows={4} label={`Loading ${noun.many}`} />}
        {loaded && status && !rows.length && (
          <ErrorState
            title={`Could not load ${noun.many}`}
            detail={status}
            onRetry={() => void refresh()}
          />
        )}
        {loaded && !status && hits === null && !groups.length && (
          <EmptyState
            title={query ? "Nothing matches this search" : "Nothing here yet"}
            detail={
              query ? "Try a different word." : `Start one with ${NEW_ITEM_LABEL[mode ?? "work"]}.`
            }
          />
        )}
      </div>
      {((status && rows.length > 0) || actionError) && (
        <p className="session-status" role="status">
          {actionError || status}
        </p>
      )}
    </div>
  );
}

const PAGE_SIZE = 100;

/**
 * A row's second line, only when it says something: a quiet list of titles
 * reads faster than one where every row repeats "2 messages" or "Done". So a
 * finished task shows nothing; one that did not finish says how it ended.
 */
function RowStatus({ state }: { state: TaskState | undefined }) {
  if (state === "needs-you" || state === "working" || state === "failed") {
    return (
      <small className={`session-row-status ${state}`}>
        <i aria-hidden />
        {TASK_STATE_LABEL[state]}
      </small>
    );
  }
  if (state === "stopped" || state === "interrupted") {
    return <small className="session-row-status">{TASK_STATE_LABEL[state]}</small>;
  }
  return null;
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

/** "Move to project": the projects to put a conversation in, from its row. */
function MoveToProject({
  row,
  leavesList,
}: {
  row: SessionSummary;
  /** The list leaves out what is in a project, so the row goes when it moves. */
  leavesList: boolean;
}) {
  const projects = useProjects((state) => state.projects);
  const changed = useProjects((state) => state.changed);
  const [open, setOpen] = useState(false);
  const button = useRef<HTMLButtonElement>(null);

  async function move(projectId: string, name: string) {
    const moveOn = leavesList && button.current ? afterRowGoes(button.current) : undefined;
    setOpen(false);
    try {
      await backend.updateSession(row.id, { project_id: projectId });
      useSession.getState().noteProjectOf(row.id, projectId);
      await changed();
      moveOn?.();
      toast({ level: "info", title: `Moved “${row.title}” to ${name}` });
    } catch (cause) {
      toast({
        level: "error",
        title: `Could not move “${row.title}”`,
        message: cause instanceof Error ? cause.message : String(cause),
      });
    }
  }

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <button ref={button} data-row-action="move" aria-label={`Move ${row.title} to a project`}>
          <FolderInput aria-hidden size={11} />
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className="move-project-menu"
          align="end"
          sideOffset={4}
          // An Enter held on the button that opens this must not choose for you.
          data-no-repeat
        >
          <p>Move to project</p>
          {(projects ?? [])
            .filter((project) => project.id !== row.project_id)
            .map((project) => (
              <button key={project.id} onClick={() => void move(project.id, project.name)}>
                <FolderClosed aria-hidden size={13} />
                <span>{project.name}</span>
              </button>
            ))}
          {!projects?.length && <small>No projects yet. Make one with + under Projects.</small>}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
