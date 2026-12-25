import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusOnMount } from "../hooks/useFocusOnMount";
import {
  AlertTriangle,
  BookOpenText,
  Check,
  ChevronRight,
  File,
  FilePlus,
  Files,
  Folder,
  FolderPlus,
  GitBranch,
  Network,
  Pencil,
  RefreshCw,
  RotateCcw,
  Save,
  Search,
  Trash2,
  X,
} from "lucide-react";
import { Panel, PanelGroup, PanelResizeHandle } from "react-resizable-panels";
import { backend, type WorkspaceTreeNode } from "../api/client";
import type { WorkspaceProfile } from "../api/types";
import { useNarrowerThan } from "../hooks/useNarrowerThan";
import { useCodeGraphLive } from "../store/codeGraphLive";
import { useSession } from "../store/session";
import {
  closeFile,
  closeUnder,
  editFile,
  isDirty,
  keepMyVersion,
  openFile,
  patchWorkspace,
  refreshListing,
  renameUnder,
  requestFile,
  restoreUnsavedFiles,
  revealFolder,
  saveFile,
  setExpanded,
  syncOpenFiles,
  takeDiskVersion,
  unsavedUnder,
  useWorkspaceFiles,
  workspaceView,
  type OpenFile,
} from "../store/workspaceFiles";
import type { RevealLine } from "./CodeEditor";
import { useConfirm } from "./ConfirmDialog";
import { fileErrorText } from "./fileErrors";
import { handleTabKeyDown } from "./tabKeyboard";
import { Skeleton } from "./ui/StateViews";

const CodeEditor = lazy(async () => {
  const module = await import("./CodeEditor");
  return { default: module.CodeEditor };
});

/** How long to gather changes before reading the disk again. */
const SYNC_DELAY_MS = 800;
/** A confirmation goes away by itself; an error stays until the next action. */
const NOTE_MS = 5_000;
/** backend/app/api_v1.py search_workspace: matches returned at most. */
const SEARCH_LIMIT = 100;

/**
 * Re-read the tree, and the open files that may have changed, when something
 * wrote to this folder: the agent, a command it ran, a revert, or the user in
 * another program. Changes are gathered first, so a run that writes twenty files
 * costs a handful of reads rather than sixty.
 */
function useDiskChanges(
  workspaceId: string | undefined,
  onChange: (paths: Set<string> | null) => void,
) {
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;
  // `null` in `pending` means "any file": the source did not say which.
  const pending = useRef<Set<string> | null>(new Set());
  const timer = useRef<number | null>(null);

  const note = useCallback((paths: Iterable<string> | null) => {
    if (paths === null) pending.current = null;
    else for (const path of paths) pending.current?.add(path.replace(/\\/g, "/"));
    timer.current ??= window.setTimeout(() => {
      const changed = pending.current;
      pending.current = new Set();
      timer.current = null;
      onChangeRef.current(changed);
    }, SYNC_DELAY_MS);
  }, []);

  useEffect(
    () => () => {
      if (timer.current !== null) window.clearTimeout(timer.current);
      timer.current = null;
      pending.current = new Set();
    },
    [workspaceId],
  );

  // Each approved write leaves a checkpoint naming its file; a revert updates it.
  const artifacts = useSession((state) => state.artifacts);
  const seen = useRef(artifacts);
  useEffect(() => {
    const before = seen.current;
    seen.current = artifacts;
    if (before === artifacts) return;
    const known = new Set(before);
    const written = artifacts
      .filter((item) => item.kind === "file_checkpoint" && !known.has(item))
      .map((item) => String(item.metadata.path ?? item.title));
    if (written.length) note(written);
  }, [artifacts, note]);

  // A command can change any file, so look at them all once the run is over.
  const busy = useSession((state) => state.busy);
  const wasBusy = useRef(busy);
  useEffect(() => {
    if (wasBusy.current && !busy) note(null);
    wasBusy.current = busy;
  }, [busy, note]);

  // The code graph's watcher sees every change to a source file, whoever made it.
  const touched = useCodeGraphLive((state) => state.touched);
  const lastTouch = useRef(Date.now());
  useEffect(() => {
    const since = lastTouch.current;
    const recent = Object.entries(touched).filter(([, at]) => at > since);
    if (!recent.length) return;
    lastTouch.current = Math.max(...recent.map(([, at]) => at));
    note(recent.map(([path]) => path));
  }, [touched, note]);

  useEffect(() => {
    if (!workspaceId) return;
    const all = () => note(null);
    window.addEventListener("flow:file-reverted", all);
    window.addEventListener("focus", all);
    return () => {
      window.removeEventListener("flow:file-reverted", all);
      window.removeEventListener("focus", all);
    };
  }, [note, workspaceId]);
}

export function CodeWorkspace({ workspace }: { workspace?: WorkspaceProfile }) {
  const workspaceId = workspace?.id;
  // Everything worth coming back to lives in the store: this tab unmounts
  // whenever another one is chosen.
  const view = useWorkspaceFiles((state) =>
    workspaceId ? state.byWorkspace[workspaceId] : undefined,
  );
  const { files, active, explorer, expanded, listing, query, search } =
    view ?? workspaceView(undefined);
  const git = listing?.git ?? null;
  // Git adds a line of its own, "!! [status truncated…]", where its list was cut.
  const changes = useMemo(
    () => (git?.status ?? []).filter((line) => !line.startsWith("!!")),
    [git?.status],
  );
  const cutShort = (git?.status.length ?? 0) > changes.length;
  const instructions = listing?.instructions ?? [];
  const [note, setNote] = useState<{ text: string; error: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState<{
    parent: string;
    kind: "file" | "directory";
  } | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [reveal, setReveal] = useState<(RevealLine & { path: string }) | null>(null);
  const confirm = useConfirm();
  // A row has three buttons beside its name, so an explorer needs some 14rem
  // for names to be read. Side by side only where that leaves the editor room:
  // from 34rem, as the other views do, it cut every name to three letters on a
  // 1920px screen. Decided here, because the panel group sets its direction
  // inline, which no container query can override.
  const frameRef = useRef<HTMLDivElement>(null);
  const stacked = useNarrowerThan(frameRef, 46);
  const focusSearch = useFocusOnMount<HTMLInputElement>();
  /** The workspace on screen, for answers that arrive after it changed. */
  const workspaceRef = useRef(workspaceId);
  workspaceRef.current = workspaceId;

  const say = useCallback((text: string) => setNote({ text, error: false }), []);
  const fail = useCallback(
    (error: unknown, path?: string) =>
      setNote({
        text: path
          ? fileErrorText(error, path)
          : error instanceof Error
            ? error.message
            : String(error),
        error: true,
      }),
    [],
  );
  useEffect(() => {
    if (!note || note.error) return;
    const timer = window.setTimeout(() => setNote(null), NOTE_MS);
    return () => window.clearTimeout(timer);
  }, [note]);

  /** Read the tree again. Quiet unless it fails, or was asked for. */
  const refresh = useCallback(
    async (asked = false) => {
      if (!workspaceId) return;
      if (asked) setLoading(true);
      try {
        await refreshListing(workspaceId);
        if (asked && workspaceRef.current === workspaceId) setNote(null);
      } catch (error) {
        if (workspaceRef.current === workspaceId) fail(error);
      } finally {
        if (asked) setLoading(false);
      }
    },
    [fail, workspaceId],
  );

  const syncDisk = useCallback(
    async (paths: Set<string> | null) => {
      if (!workspaceId) return;
      const [closed] = await Promise.all([syncOpenFiles(workspaceId, paths), refresh()]);
      if (closed.length && workspaceRef.current === workspaceId) {
        say(`Closed ${closed.join(", ")}: no longer in the folder.`);
      }
    },
    [refresh, say, workspaceId],
  );
  useDiskChanges(workspaceId, (paths) => void syncDisk(paths));

  // On arrival: whatever changed while this tab was not on screen, and the
  // files that had unsaved edits when Flow was last closed.
  useEffect(() => {
    setCreating(null);
    setRenaming(null);
    setDraft("");
    setNote(null);
    if (!workspaceId) return;
    void syncDisk(null);
    void restoreUnsavedFiles(workspaceId).then((count) => {
      if (count && workspaceRef.current === workspaceId) {
        say(`Restored unsaved edits in ${count === 1 ? "1 file" : `${count} files`}.`);
      }
    });
  }, [say, syncDisk, workspaceId]);

  const current = files.find((file) => file.path === active) ?? null;
  const dirty = current ? isDirty(current) : false;
  const lines = useMemo(() => current?.content.split("\n").length ?? 1, [current?.content]);

  const open = useCallback(
    async (path: string, line: number | null = null, nonce = 0) => {
      if (!workspaceId || !path) return;
      try {
        await openFile(workspaceId, path);
        if (workspaceRef.current !== workspaceId) return;
        setNote(null);
        setReveal(line === null ? null : { path, line, nonce });
      } catch (error) {
        if (workspaceRef.current === workspaceId) fail(error, path);
      }
    },
    [fail, workspaceId],
  );

  // A file asked for elsewhere: the code map, or a search result here. It waits
  // in the store, because the request usually comes before this tab is mounted.
  const request = useWorkspaceFiles((state) => state.request);
  useEffect(() => {
    if (!request || request.workspaceId !== workspaceId) return;
    useWorkspaceFiles.setState({ request: null });
    void open(request.path, request.line, request.nonce);
  }, [open, request, workspaceId]);

  async function save() {
    if (!workspaceId || !current) return;
    const path = current.path;
    try {
      const result = await saveFile(workspaceId, path);
      if (result === "saved") {
        void refresh();
        say(`Saved ${path}.`);
      } else if (result === "changed-on-disk") {
        // The bar over the editor says what happened and offers both versions.
        setNote(null);
      }
    } catch (error) {
      if (workspaceRef.current === workspaceId) fail(error, path);
    }
  }

  // Stable: a new function on every keystroke makes the editor reconfigure itself.
  const editing = current?.path;
  const edit = useCallback(
    (content: string) => {
      if (workspaceId && editing) editFile(workspaceId, editing, content);
    },
    [editing, workspaceId],
  );

  const searches = useRef(0);
  async function runSearch() {
    const text = query.trim();
    if (!workspaceId || !text) return;
    const mine = ++searches.current;
    setLoading(true);
    try {
      const result = await backend.searchWorkspace(workspaceId, text);
      if (mine !== searches.current) return;
      patchWorkspace(workspaceId, { search: { query: text, matches: result.matches } });
      setNote(null);
    } catch (error) {
      if (mine === searches.current) fail(error);
    } finally {
      if (mine === searches.current) setLoading(false);
    }
  }

  function beginCreate(parent: string, kind: "file" | "directory") {
    setRenaming(null);
    setCreating({ parent, kind });
    setDraft("");
  }

  function beginRename(node: WorkspaceTreeNode) {
    setCreating(null);
    setRenaming(node.path);
    setDraft(node.name);
  }

  function cancelEntryEdit() {
    setCreating(null);
    setRenaming(null);
    setDraft("");
  }

  /** Apply whichever inline entry edit is open. */
  async function submitEntryEdit() {
    if (!workspaceId) return;
    const name = draft.trim();
    if (!name) return;
    try {
      if (creating) {
        const path = creating.parent ? `${creating.parent}/${name}` : name;
        const created = await backend.createWorkspaceEntry(workspaceId, {
          path,
          kind: creating.kind,
        });
        cancelEntryEdit();
        if (creating.parent) setExpanded(workspaceId, creating.parent, true);
        await refresh();
        if (creating.kind === "file") await open(created.path);
        if (workspaceRef.current === workspaceId) say(`Created ${created.path}`);
        return;
      }
      if (renaming) {
        const parent = renaming.split("/").slice(0, -1).join("/");
        const nextPath = parent ? `${parent}/${name}` : name;
        if (nextPath === renaming) {
          cancelEntryEdit();
          return;
        }
        await backend.renameWorkspaceEntry(workspaceId, {
          path: renaming,
          new_path: nextPath,
        });
        renameUnder(workspaceId, renaming, nextPath);
        cancelEntryEdit();
        await refresh();
        if (workspaceRef.current === workspaceId) say(`Renamed to ${nextPath}`);
      }
    } catch (error) {
      if (workspaceRef.current === workspaceId) fail(error);
    }
  }

  async function deleteEntry(node: WorkspaceTreeNode) {
    if (!workspaceId) return;
    const directory = node.kind === "directory";
    const unsaved = unsavedUnder(workspaceId, node.path).length;
    const lost = unsaved
      ? ` ${unsaved === 1 ? "Unsaved edits in an open file go" : `Unsaved edits in ${unsaved} open files go`} with it.`
      : "";
    if (
      !(await confirm({
        title: `Delete ${node.path}?`,
        body:
          (directory
            ? "The folder and everything inside it are removed from disk. This cannot be undone."
            : "The file is removed from disk. This cannot be undone.") + lost,
        confirmLabel: "Delete",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      const result = await backend.deleteWorkspaceEntry(workspaceId, node.path);
      cancelEntryEdit();
      // Editing a tab whose file no longer exists would silently recreate it.
      closeUnder(workspaceId, node.path);
      await refresh();
      if (workspaceRef.current !== workspaceId) return;
      say(
        directory
          ? `Deleted ${result.path} and ${result.removed - 1} item${result.removed === 2 ? "" : "s"} inside it`
          : `Deleted ${result.path}`,
      );
    } catch (error) {
      if (workspaceRef.current === workspaceId) fail(error);
    }
  }

  async function close(file: OpenFile) {
    if (!workspaceId) return;
    if (
      (isDirty(file) || file.disk) &&
      !(await confirm({
        title: `Close ${file.path}?`,
        body: "Its unsaved editor changes are discarded.",
        confirmLabel: "Discard changes",
        tone: "danger",
      }))
    )
      return;
    closeFile(workspaceId, file.path);
  }

  if (!workspace || !workspaceId) {
    return (
      <div className="artifact-empty">
        <Files aria-hidden size={28} />
        <h2>No workspace selected</h2>
        <p>Register a project in Settings to use the explorer and syntax-aware editor.</p>
      </div>
    );
  }

  return (
    <div className="code-workspace-frame" ref={frameRef}>
      <PanelGroup
        // Remounted per direction, with its own saved layout: a stored
        // side-by-side split is meaningless as a top/bottom one.
        key={stacked ? "stacked" : "split"}
        autoSaveId={stacked ? "flow:code-workspace-layout:stacked" : "flow:code-workspace-layout"}
        className="code-workspace"
        direction={stacked ? "vertical" : "horizontal"}
      >
        <Panel
          id="code-explorer"
          order={1}
          defaultSize={stacked ? 40 : 32}
          minSize={stacked ? 20 : 24}
          maxSize={stacked ? 70 : 45}
        >
          <aside className="file-explorer">
            <header className="explorer-header">
              <strong>{workspace.name}</strong>
              <button
                onClick={() => beginCreate("", "file")}
                aria-label="New file"
                title="New file"
              >
                <FilePlus aria-hidden size={13} />
              </button>
              <button
                onClick={() => beginCreate("", "directory")}
                aria-label="New folder"
                title="New folder"
              >
                <FolderPlus aria-hidden size={13} />
              </button>
              <button
                onClick={() => void refresh(true)}
                disabled={loading}
                aria-label="Refresh workspace"
                title="Refresh"
              >
                <RefreshCw aria-hidden size={13} />
              </button>
            </header>
            <div className="explorer-tabs" role="tablist" aria-label="Project explorer">
              {(
                [
                  ["files", Files, "Files"],
                  ["search", Search, "Search"],
                  ["git", GitBranch, "Source control"],
                ] as const
              ).map(([id, Icon, label]) => (
                <button
                  key={id}
                  role="tab"
                  id={`explorer-tab-${id}`}
                  aria-controls={`explorer-panel-${id}`}
                  aria-selected={explorer === id}
                  tabIndex={explorer === id ? 0 : -1}
                  className={explorer === id ? "active" : ""}
                  title={label}
                  aria-label={label}
                  onClick={() => patchWorkspace(workspaceId, { explorer: id })}
                  onKeyDown={handleTabKeyDown}
                >
                  <Icon aria-hidden size={14} />
                  {id === "git" && changes.length > 0 && <span>{changes.length}</span>}
                </button>
              ))}
            </div>

            {explorer === "files" && (
              <div
                className="explorer-scroll"
                role="tabpanel"
                id="explorer-panel-files"
                aria-labelledby="explorer-tab-files"
              >
                <div className="file-tree">
                  {creating?.parent === "" && (
                    <form
                      className="tree-inline"
                      onSubmit={(event) => {
                        event.preventDefault();
                        void submitEntryEdit();
                      }}
                    >
                      <input
                        ref={focusSearch}
                        maxLength={200}
                        value={draft}
                        aria-label={
                          creating.kind === "directory" ? "New folder name" : "New file name"
                        }
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => event.key === "Escape" && cancelEntryEdit()}
                      />
                      <button type="submit" disabled={!draft.trim()} aria-label="Confirm name">
                        <Check aria-hidden size={11} />
                      </button>
                      <button type="button" onClick={cancelEntryEdit} aria-label="Cancel">
                        <X aria-hidden size={11} />
                      </button>
                    </form>
                  )}
                  {!listing && !note?.error && <Skeleton rows={6} label="Loading the files" />}
                  {listing?.entries.length === 0 && !creating && (
                    <p className="empty-sidebar">
                      This folder is empty. Add a file with the buttons above.
                    </p>
                  )}
                  <Tree
                    nodes={listing?.entries ?? []}
                    open={open}
                    actions={{
                      onRename: beginRename,
                      onDelete: (node) => void deleteEntry(node),
                      onCreateIn: beginCreate,
                      onShowInGraph: (node) => useCodeGraphLive.getState().requestFocus(node.path),
                    }}
                    renaming={renaming}
                    creating={creating}
                    draft={draft}
                    onDraft={setDraft}
                    onSubmit={() => void submitEntryEdit()}
                    onCancel={cancelEntryEdit}
                    expanded={expanded}
                    onExpand={(path, isOpen) => setExpanded(workspaceId, path, isOpen)}
                  />
                  {listing?.truncated && (
                    <p className="empty-sidebar">
                      This folder is large, so some files are not listed. Search finds them all.
                    </p>
                  )}
                </div>
                {instructions.length > 0 && (
                  <div className="explorer-section">
                    <header>
                      <BookOpenText aria-hidden size={12} /> Workspace instructions
                    </header>
                    {instructions.map((item) => (
                      <button key={item.path} onClick={() => void open(item.path)}>
                        <span>{item.path}</span>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}

            {explorer === "search" && (
              <div
                className="explorer-scroll"
                role="tabpanel"
                id="explorer-panel-search"
                aria-labelledby="explorer-tab-search"
              >
                <div className="explorer-search">
                  <input
                    value={query}
                    onChange={(event) => patchWorkspace(workspaceId, { query: event.target.value })}
                    onKeyDown={(event) => event.key === "Enter" && void runSearch()}
                    placeholder="Search text across files"
                    aria-label="Search workspace"
                  />
                  <button
                    onClick={() => void runSearch()}
                    disabled={loading || !query.trim()}
                    aria-label="Run search"
                  >
                    <Search aria-hidden size={13} />
                  </button>
                </div>
                <div className="search-results">
                  {search && (
                    <header>
                      <span>
                        {search.matches.length >= SEARCH_LIMIT
                          ? `First ${SEARCH_LIMIT} results`
                          : `${search.matches.length} result${search.matches.length === 1 ? "" : "s"}`}
                      </span>
                      <button
                        aria-label="Clear search results"
                        title="Clear results"
                        onClick={() => patchWorkspace(workspaceId, { search: null, query: "" })}
                      >
                        <X aria-hidden size={11} />
                      </button>
                    </header>
                  )}
                  {search?.matches.map((match) => (
                    <button
                      key={`${match.path}:${match.line}`}
                      title={`${match.path}:${match.line}`}
                      onClick={() => requestFile(workspaceId, match.path, match.line)}
                    >
                      <strong>
                        {match.path}:{match.line}
                      </strong>
                      <small>{match.preview}</small>
                    </button>
                  ))}
                  {!search?.matches.length && (
                    <p className="empty-sidebar">
                      {search
                        ? `Nothing in this folder contains “${search.query}”.`
                        : "Type some text and press Enter to find it in this folder's files."}
                    </p>
                  )}
                </div>
              </div>
            )}

            {explorer === "git" && (
              <div
                className="explorer-scroll"
                role="tabpanel"
                id="explorer-panel-git"
                aria-labelledby="explorer-tab-git"
              >
                <div className="git-summary">
                  <GitBranch aria-hidden size={13} />
                  <strong>{git?.branch ?? "No branch"}</strong>
                  <span>
                    {git?.available
                      ? `${changes.length}${cutShort ? "+" : ""} changed`
                      : git
                        ? "Unavailable"
                        : ""}
                  </span>
                </div>
                <div className="explorer-section git-files">
                  {git?.available && changes.length === 0 && <p>Working tree is clean.</p>}
                  {git?.available ? (
                    changes.slice(0, GIT_ROWS).map((line) => {
                      const path = gitPath(line);
                      const why = gitUnreadable(line, path);
                      return (
                        <button
                          key={line}
                          disabled={why !== null}
                          title={why ?? `${gitState(line)}: ${path}`}
                          onClick={() => {
                            // Git names a new folder, not the files in it.
                            if (path.endsWith("/")) revealFolder(workspaceId, path);
                            else void open(path);
                          }}
                        >
                          <code>{line.slice(0, 2)}</code>
                          <span>{path}</span>
                        </button>
                      );
                    })
                  ) : (
                    <p>
                      {git
                        ? git.error || "This workspace is not a Git repository."
                        : "Reading the repository…"}
                    </p>
                  )}
                  {(changes.length > GIT_ROWS || cutShort) && (
                    <p>
                      {cutShort
                        ? "More files have changed than are listed here."
                        : `and ${(changes.length - GIT_ROWS).toLocaleString()} more changed files`}
                    </p>
                  )}
                </div>
              </div>
            )}
          </aside>
        </Panel>
        <PanelResizeHandle className={`workbench-resize-handle ${stacked ? "horizontal" : ""}`} />
        <Panel
          id="code-editor"
          order={2}
          defaultSize={stacked ? 60 : 68}
          minSize={stacked ? 30 : 45}
        >
          <section className="editor-area">
            <div className="editor-tabs">
              {files.map((file) => (
                <div
                  className={`editor-tab ${active === file.path ? "active" : ""}`}
                  key={file.path}
                >
                  <button
                    onClick={() => patchWorkspace(workspaceId, { active: file.path })}
                    aria-current={active === file.path ? "true" : undefined}
                    title={isDirty(file) ? `${file.path} · unsaved` : file.path}
                  >
                    <File aria-hidden size={12} />
                    <span>
                      {isDirty(file) && (
                        <>
                          <span aria-hidden>● </span>
                          <span className="sr-only">Unsaved: </span>
                        </>
                      )}
                      {file.path.split("/").pop()}
                    </span>
                  </button>
                  <button onClick={() => void close(file)} aria-label={`Close ${file.path}`}>
                    <X aria-hidden size={11} />
                  </button>
                </div>
              ))}
            </div>
            {current ? (
              <>
                <div className="editor-toolbar">
                  <code>{current.path}</code>
                  <span>
                    {current.language} · {lines.toLocaleString()} {lines === 1 ? "line" : "lines"}
                  </span>
                  <button
                    disabled={!dirty || current.disk !== null}
                    title="Go back to the saved text (Ctrl+Z brings your edits back)"
                    onClick={() => editFile(workspaceId, current.path, current.savedContent)}
                  >
                    <RotateCcw aria-hidden size={11} /> Revert
                  </button>
                  <button
                    onClick={() => useCodeGraphLive.getState().requestFocus(current.path)}
                    title="Show this file in the code graph"
                  >
                    <Network aria-hidden size={11} /> Graph
                  </button>
                  <button
                    className="save-file"
                    disabled={!dirty || current.disk !== null}
                    title="Save (Ctrl+S)"
                    onClick={() => void save()}
                  >
                    <Save aria-hidden size={11} /> Save
                  </button>
                </div>
                {current.disk && (
                  <div className="editor-conflict" role="alert">
                    <AlertTriangle aria-hidden size={14} />
                    <span>
                      {current.disk.deleted
                        ? "This file was deleted while it had unsaved edits here."
                        : "This file changed on disk while it had unsaved edits here."}
                    </span>
                    <button onClick={() => takeDiskVersion(workspaceId, current.path)}>
                      {current.disk.deleted ? "Close it" : "Load the new version"}
                    </button>
                    <button onClick={() => keepMyVersion(workspaceId, current.path)}>
                      Keep my edits
                    </button>
                  </div>
                )}
                <Suspense fallback={<Skeleton rows={6} label="Loading the editor" />}>
                  <CodeEditor
                    path={current.path}
                    documentKey={`${workspaceId}:${current.path}`}
                    value={current.content}
                    onChange={edit}
                    onSave={() => void save()}
                    reveal={reveal?.path === current.path ? reveal : null}
                    onRevealed={() => setReveal(null)}
                  />
                </Suspense>
              </>
            ) : (
              <div className="artifact-empty">
                <File aria-hidden size={28} />
                <h2>Open a file</h2>
                <p>
                  Browse, search, or choose a changed file. A save never overwrites a change made
                  outside the editor.
                </p>
              </div>
            )}
            {note && (
              <div className={`editor-status${note.error ? " error" : ""}`} role="status">
                {note.text}
                {note.error && (
                  <button onClick={() => setNote(null)} aria-label="Dismiss this message">
                    <X aria-hidden size={11} />
                  </button>
                )}
              </div>
            )}
          </section>
        </Panel>
      </PanelGroup>
    </div>
  );
}

/** Rename and delete for one tree row, plus "new here" on a directory. */
interface EntryActions {
  onRename: (node: WorkspaceTreeNode) => void;
  onDelete: (node: WorkspaceTreeNode) => void;
  onCreateIn: (parent: string, kind: "file" | "directory") => void;
  onShowInGraph?: (node: WorkspaceTreeNode) => void;
}

function Tree({
  nodes,
  open,
  actions,
  renaming,
  creating,
  draft,
  onDraft,
  onSubmit,
  onCancel,
  expanded,
  onExpand,
}: {
  nodes: WorkspaceTreeNode[];
  open: (path: string) => Promise<void>;
  actions: EntryActions;
  renaming: string | null;
  creating: { parent: string; kind: "file" | "directory" } | null;
  draft: string;
  onDraft: (value: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
  expanded: ReadonlySet<string>;
  onExpand: (path: string, open: boolean) => void;
}) {
  const focusName = useFocusOnMount<HTMLInputElement>();
  const inline = (label: string) => (
    <form
      className="tree-inline"
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      <input
        ref={focusName}
        maxLength={200}
        value={draft}
        aria-label={label}
        onChange={(event) => onDraft(event.target.value)}
        onKeyDown={(event) => event.key === "Escape" && onCancel()}
      />
      <button type="submit" disabled={!draft.trim()} aria-label="Confirm name">
        <Check aria-hidden size={11} />
      </button>
      <button type="button" onClick={onCancel} aria-label="Cancel">
        <X aria-hidden size={11} />
      </button>
    </form>
  );

  return (
    <>
      {nodes.map((node) =>
        node.kind === "directory" ? (
          <details
            key={node.path}
            open={expanded.has(node.path)}
            onToggle={(event) => onExpand(node.path, event.currentTarget.open)}
          >
            <summary>
              <ChevronRight className="tree-chevron" aria-hidden size={11} />
              <Folder aria-hidden size={12} />
              {renaming === node.path ? (
                inline(`Rename ${node.name}`)
              ) : (
                <>
                  <span>{node.name}</span>
                  <RowActions node={node} actions={actions} />
                </>
              )}
            </summary>
            {/* Children mount only while the folder is open, so a large
                repository's tree costs what is on screen, not every file. */}
            {(expanded.has(node.path) || creating?.parent === node.path) && (
              <div className="tree-children">
                {creating?.parent === node.path &&
                  inline(
                    creating.kind === "directory"
                      ? `New folder in ${node.name}`
                      : `New file in ${node.name}`,
                  )}
                {!node.children && <p className="empty-sidebar">Reading…</p>}
                {node.children?.length === 0 && creating?.parent !== node.path && (
                  <p className="empty-sidebar">Empty folder</p>
                )}
                <Tree
                  nodes={node.children ?? []}
                  open={open}
                  actions={actions}
                  renaming={renaming}
                  creating={creating}
                  draft={draft}
                  onDraft={onDraft}
                  onSubmit={onSubmit}
                  onCancel={onCancel}
                  expanded={expanded}
                  onExpand={onExpand}
                />
              </div>
            )}
          </details>
        ) : renaming === node.path ? (
          <div key={node.path} className="tree-row">
            {inline(`Rename ${node.name}`)}
          </div>
        ) : (
          <div key={node.path} className="tree-row">
            {/* Named explicitly: rename and delete sit alongside and would
                otherwise share the file name as their accessible name. */}
            <button aria-label={`Open ${node.name}`} onClick={() => void open(node.path)}>
              <File aria-hidden size={11} />
              <span>{node.name}</span>
            </button>
            <RowActions node={node} actions={actions} />
          </div>
        ),
      )}
    </>
  );
}

function RowActions({ node, actions }: { node: WorkspaceTreeNode; actions: EntryActions }) {
  // Inside a <summary> a plain click toggles the folder, so every action here
  // has to claim the event before the disclosure sees it.
  const claim = (run: () => void) => (event: React.MouseEvent) => {
    event.preventDefault();
    event.stopPropagation();
    run();
  };
  return (
    <span className="tree-actions">
      {node.kind === "directory" && (
        <>
          <button
            aria-label={`New file in ${node.name}`}
            title="New file"
            onClick={claim(() => actions.onCreateIn(node.path, "file"))}
          >
            <FilePlus aria-hidden size={11} />
          </button>
          <button
            aria-label={`New folder in ${node.name}`}
            title="New folder"
            onClick={claim(() => actions.onCreateIn(node.path, "directory"))}
          >
            <FolderPlus aria-hidden size={11} />
          </button>
        </>
      )}
      {node.kind === "file" && actions.onShowInGraph && (
        <button
          aria-label={`Show ${node.name} in the code graph`}
          title="Show in graph"
          onClick={claim(() => actions.onShowInGraph?.(node))}
        >
          <Network aria-hidden size={11} />
        </button>
      )}
      <button
        aria-label={`Rename ${node.name}`}
        title="Rename"
        onClick={claim(() => actions.onRename(node))}
      >
        <Pencil aria-hidden size={11} />
      </button>
      <button
        aria-label={`Delete ${node.name}`}
        title="Delete"
        onClick={claim(() => actions.onDelete(node))}
      >
        <Trash2 aria-hidden size={11} />
      </button>
    </span>
  );
}

const GIT_ROWS = 200;

/** The path a `git status --short` line is about; a rename's new one. */
function gitPath(line: string): string {
  const path = line.slice(3).split(" -> ").pop()?.trim() ?? "";
  return path.replace(/^"|"$/g, "");
}

/** What Git's two letters say, in words. */
function gitState(line: string): string {
  const code = line.slice(0, 2);
  if (code === "??") return "New";
  if (code === "UU" || code === "AA" || code === "DD" || code.includes("U")) return "In conflict";
  if (code.includes("D")) return "Deleted";
  if (code.includes("R")) return "Renamed";
  if (code.includes("A")) return "Added";
  return "Changed";
}

/** Why a changed file cannot be opened here, or null when it can. */
function gitUnreadable(line: string, path: string): string | null {
  if (path.startsWith("../")) return `${path} is outside this workspace`;
  if (gitState(line) === "Deleted") return `${path} was deleted`;
  return null;
}
