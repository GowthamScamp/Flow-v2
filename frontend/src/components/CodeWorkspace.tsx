import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useFocusOnMount } from "../hooks/useFocusOnMount";
import {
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
import { useConfirm } from "./ConfirmDialog";
import { handleTabKeyDown } from "./tabKeyboard";

const CodeEditor = lazy(async () => {
  const module = await import("./CodeEditor");
  return { default: module.CodeEditor };
});

interface OpenFile {
  path: string;
  content: string;
  savedContent: string;
  sha256: string;
  language: string;
}

type ExplorerView = "files" | "search" | "git";

export function CodeWorkspace({ workspace }: { workspace?: WorkspaceProfile }) {
  const [tree, setTree] = useState<WorkspaceTreeNode[]>([]);
  const [files, setFiles] = useState<OpenFile[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [explorerView, setExplorerView] = useState<ExplorerView>("files");
  const [expandedDirs, setExpandedDirs] = useState<Set<string>>(() => new Set());
  const [query, setQuery] = useState("");
  const [matches, setMatches] = useState<{ path: string; line: number; preview: string }[]>([]);
  const [git, setGit] = useState<{
    available: boolean;
    branch: string | null;
    status: string[];
    error: string | null;
  } | null>(null);
  const [instructions, setInstructions] = useState<{ path: string; content: string }[]>([]);
  const [status, setStatus] = useState("");
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState<{
    parent: string;
    kind: "file" | "directory";
  } | null>(null);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const confirm = useConfirm();
  // Side by side, the explorer got a quarter of a panel that is ~27rem wide by
  // default, and every file name truncated to its first letter. The stylesheet
  // already stacks this view below 34rem, but the panel group sets its
  // direction inline, which no container query can override.
  const frameRef = useRef<HTMLDivElement>(null);
  const stacked = useNarrowerThan(frameRef, 34);
  const contextGeneration = useRef(0);
  const refreshGeneration = useRef(0);
  const searchGeneration = useRef(0);
  const focusSearch = useFocusOnMount<HTMLInputElement>();
  const workspaceId = workspace?.id;

  const refreshWorkspace = useCallback(async () => {
    if (!workspaceId) return;
    const context = contextGeneration.current;
    const request = ++refreshGeneration.current;
    setLoading(true);
    try {
      const [nextTree, nextGit, nextInstructions] = await Promise.all([
        backend.workspaceTree(workspaceId),
        backend.git(workspaceId),
        backend.instructions(workspaceId),
      ]);
      if (context !== contextGeneration.current || request !== refreshGeneration.current) return;
      setTree(nextTree.entries);
      setGit(nextGit);
      setInstructions(nextInstructions.instructions);
      setStatus("");
    } catch (error) {
      if (context !== contextGeneration.current || request !== refreshGeneration.current) return;
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      if (context === contextGeneration.current && request === refreshGeneration.current) {
        setLoading(false);
      }
    }
  }, [workspaceId]);

  useEffect(() => {
    contextGeneration.current += 1;
    refreshGeneration.current += 1;
    searchGeneration.current += 1;
    setTree([]);
    setFiles([]);
    setActive(null);
    setMatches([]);
    setCreating(null);
    setRenaming(null);
    setDraft("");
    void refreshWorkspace();
  }, [refreshWorkspace]);

  useEffect(() => {
    if (!workspaceId) return;
    const handleRevert = (event: Event) => {
      const detail = (event as CustomEvent<{ path?: string; deleted?: boolean }>).detail;
      const path = detail?.path;
      if (!path) return;
      if (detail.deleted) {
        setFiles((items) => items.filter((item) => item.path !== path));
        setActive((value) => (value === path ? null : value));
      } else {
        const context = contextGeneration.current;
        void backend
          .readFile(workspaceId, path)
          .then((value) => {
            if (context !== contextGeneration.current) return;
            setFiles((items) =>
              items.map((file) =>
                file.path === path ? { ...value, savedContent: value.content } : file,
              ),
            );
          })
          .catch((error) => {
            if (context === contextGeneration.current) {
              setStatus(error instanceof Error ? error.message : String(error));
            }
          });
      }
      void refreshWorkspace();
    };
    window.addEventListener("friday:file-reverted", handleRevert);
    return () => window.removeEventListener("friday:file-reverted", handleRevert);
  }, [refreshWorkspace, workspaceId]);

  const current = files.find((file) => file.path === active) ?? null;
  const dirty = current ? current.content !== current.savedContent : false;
  const lines = useMemo(() => current?.content.split("\n").length ?? 1, [current?.content]);

  const open = useCallback(
    async (path: string) => {
      if (!workspaceId || !path) return;
      if (files.some((file) => file.path === path)) {
        setActive(path);
        return;
      }
      const context = contextGeneration.current;
      try {
        const value = await backend.readFile(workspaceId, path);
        if (context !== contextGeneration.current) return;
        setFiles((items) =>
          items.some((item) => item.path === path)
            ? items
            : [...items, { ...value, savedContent: value.content }],
        );
        setActive(path);
        setStatus("");
      } catch (error) {
        if (context !== contextGeneration.current) return;
        setStatus(error instanceof Error ? error.message : String(error));
      }
    },
    [files, workspaceId],
  );

  // Opening a file from somewhere else in the app -- today the code map, which
  // knows the file a graph node lives in but has no way to reach this editor.
  useEffect(() => {
    if (!workspaceId) return;
    const handleOpen = (event: Event) => {
      const detail = (event as CustomEvent<{ path?: string }>).detail;
      if (detail?.path) void open(detail.path);
    };
    window.addEventListener("friday:open-file", handleOpen);
    return () => window.removeEventListener("friday:open-file", handleOpen);
  }, [workspaceId, open]);

  async function save() {
    if (!workspace || !current || !dirty) return;
    const context = contextGeneration.current;
    try {
      const value = await backend.saveFile(workspace.id, {
        path: current.path,
        content: current.content,
        expected_sha256: current.sha256,
      });
      if (context !== contextGeneration.current) return;
      setFiles((items) =>
        items.map((file) =>
          file.path === current.path
            ? { ...file, savedContent: file.content, sha256: value.sha256 }
            : file,
        ),
      );
      await refreshWorkspace();
      setStatus(`Saved ${current.path} atomically.`);
    } catch (error) {
      if (context !== contextGeneration.current) return;
      setStatus(
        error instanceof Error
          ? `${error.message} Reload the file before retrying if it changed on disk.`
          : String(error),
      );
    }
  }

  async function search() {
    if (!workspace || !query.trim()) return;
    const context = contextGeneration.current;
    const request = ++searchGeneration.current;
    setLoading(true);
    try {
      const result = await backend.searchWorkspace(workspace.id, query.trim());
      if (context !== contextGeneration.current || request !== searchGeneration.current) return;
      setMatches(result.matches);
      setStatus("");
    } catch (error) {
      if (context !== contextGeneration.current || request !== searchGeneration.current) return;
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      if (context === contextGeneration.current && request === searchGeneration.current) {
        setLoading(false);
      }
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
    if (!workspace) return;
    const name = draft.trim();
    if (!name) return;
    const context = contextGeneration.current;
    try {
      if (creating) {
        const path = creating.parent ? `${creating.parent}/${name}` : name;
        const created = await backend.createWorkspaceEntry(workspace.id, {
          path,
          kind: creating.kind,
        });
        cancelEntryEdit();
        await refreshWorkspace();
        if (context !== contextGeneration.current) return;
        if (creating.kind === "file") await open(created.path);
        setStatus(`Created ${created.path}`);
        return;
      }
      if (renaming) {
        const parent = renaming.split("/").slice(0, -1).join("/");
        const nextPath = parent ? `${parent}/${name}` : name;
        if (nextPath === renaming) {
          cancelEntryEdit();
          return;
        }
        await backend.renameWorkspaceEntry(workspace.id, {
          path: renaming,
          new_path: nextPath,
        });
        const previous = renaming;
        cancelEntryEdit();
        await refreshWorkspace();
        if (context !== contextGeneration.current) return;
        // An open tab still points at the old path, and saving through it would
        // recreate the file under its former name.
        setFiles((items) =>
          items.map((file) =>
            file.path === previous || file.path.startsWith(`${previous}/`)
              ? { ...file, path: file.path.replace(previous, nextPath) }
              : file,
          ),
        );
        setActive((value) =>
          value === previous || value?.startsWith(`${previous}/`)
            ? value.replace(previous, nextPath)
            : value,
        );
        setStatus(`Renamed to ${nextPath}`);
      }
    } catch (error) {
      if (context !== contextGeneration.current) return;
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function deleteEntry(node: WorkspaceTreeNode) {
    if (!workspace) return;
    const directory = node.kind === "directory";
    if (
      !(await confirm({
        title: `Delete ${node.path}?`,
        body: directory
          ? "The folder and everything inside it are removed from disk. This cannot be undone."
          : "The file is removed from disk. This cannot be undone.",
        confirmLabel: "Delete",
        tone: "danger",
      }))
    ) {
      return;
    }
    const context = contextGeneration.current;
    try {
      const result = await backend.deleteWorkspaceEntry(workspace.id, node.path);
      cancelEntryEdit();
      await refreshWorkspace();
      if (context !== contextGeneration.current) return;
      // Editing a tab whose file no longer exists would silently recreate it.
      setFiles((items) =>
        items.filter((file) => file.path !== node.path && !file.path.startsWith(`${node.path}/`)),
      );
      setActive((value) =>
        value === node.path || value?.startsWith(`${node.path}/`) ? null : value,
      );
      setStatus(
        directory
          ? `Deleted ${result.path} and ${result.removed - 1} item${result.removed === 2 ? "" : "s"} inside it`
          : `Deleted ${result.path}`,
      );
    } catch (error) {
      if (context !== contextGeneration.current) return;
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function closeFile(file: OpenFile) {
    if (
      file.content !== file.savedContent &&
      !(await confirm({
        title: `Close ${file.path}?`,
        body: "Its unsaved editor changes are discarded.",
        confirmLabel: "Discard changes",
        tone: "danger",
      }))
    )
      return;
    setFiles((items) => items.filter((item) => item.path !== file.path));
    if (active === file.path) {
      const index = files.findIndex((item) => item.path === file.path);
      setActive(files[index + 1]?.path ?? files[index - 1]?.path ?? null);
    }
  }

  if (!workspace) {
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
        autoSaveId={
          stacked ? "friday:code-workspace-layout:stacked" : "friday:code-workspace-layout"
        }
        className="code-workspace"
        direction={stacked ? "vertical" : "horizontal"}
      >
        <Panel
          id="code-explorer"
          order={1}
          defaultSize={stacked ? 40 : 24}
          minSize={stacked ? 20 : 17}
          maxSize={stacked ? 70 : 38}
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
                onClick={() => void refreshWorkspace()}
                disabled={loading}
                aria-label="Refresh workspace"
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
                  aria-selected={explorerView === id}
                  tabIndex={explorerView === id ? 0 : -1}
                  className={explorerView === id ? "active" : ""}
                  title={label}
                  aria-label={label}
                  onClick={() => setExplorerView(id)}
                  onKeyDown={handleTabKeyDown}
                >
                  <Icon aria-hidden size={14} />
                  {id === "git" && git?.status.length ? <span>{git.status.length}</span> : null}
                </button>
              ))}
            </div>

            {explorerView === "files" && (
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
                  <Tree
                    nodes={tree}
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
                    expanded={expandedDirs}
                    setExpanded={setExpandedDirs}
                  />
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

            {explorerView === "search" && (
              <div
                className="explorer-scroll"
                role="tabpanel"
                id="explorer-panel-search"
                aria-labelledby="explorer-tab-search"
              >
                <div className="explorer-search">
                  <input
                    value={query}
                    onChange={(event) => setQuery(event.target.value)}
                    onKeyDown={(event) => event.key === "Enter" && void search()}
                    placeholder="Search text across files"
                    aria-label="Search workspace"
                  />
                  <button
                    onClick={() => void search()}
                    disabled={loading || !query.trim()}
                    aria-label="Run search"
                  >
                    <Search aria-hidden size={13} />
                  </button>
                </div>
                <div className="search-results">
                  <header>
                    <span>{matches.length} results</span>
                    {matches.length > 0 && (
                      <button
                        aria-label="Clear search results"
                        title="Clear results"
                        onClick={() => setMatches([])}
                      >
                        <X aria-hidden size={11} />
                      </button>
                    )}
                  </header>
                  {matches.map((match) => (
                    <button
                      key={`${match.path}:${match.line}`}
                      onClick={() => void open(match.path)}
                    >
                      <strong>
                        {match.path}:{match.line}
                      </strong>
                      <small>{match.preview}</small>
                    </button>
                  ))}
                  {!matches.length && (
                    <p className="empty-sidebar">
                      Enter a text query to search the registered workspace.
                    </p>
                  )}
                </div>
              </div>
            )}

            {explorerView === "git" && (
              <div
                className="explorer-scroll"
                role="tabpanel"
                id="explorer-panel-git"
                aria-labelledby="explorer-tab-git"
              >
                <div className="git-summary">
                  <GitBranch aria-hidden size={13} />
                  <strong>{git?.branch ?? "No branch"}</strong>
                  <span>{git?.available ? `${git.status.length} changed` : "Unavailable"}</span>
                </div>
                <div className="explorer-section git-files">
                  {git?.available && git.status.length === 0 && <p>Working tree is clean.</p>}
                  {git?.available ? (
                    git.status.slice(0, 200).map((line) => {
                      const path = gitPath(line);
                      return (
                        <button key={line} onClick={() => void open(path)}>
                          <code>{line.slice(0, 2)}</code>
                          <span>{line.slice(3)}</span>
                        </button>
                      );
                    })
                  ) : (
                    <p>{git?.error || "This workspace is not a Git repository."}</p>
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
          defaultSize={stacked ? 60 : 76}
          minSize={stacked ? 30 : 45}
        >
          <section className="editor-area">
            <div className="editor-tabs">
              {files.map((file) => (
                <div
                  className={`editor-tab ${active === file.path ? "active" : ""}`}
                  key={file.path}
                >
                  <button onClick={() => setActive(file.path)} title={file.path}>
                    <File aria-hidden size={12} />
                    <span>
                      {file.content !== file.savedContent ? "● " : ""}
                      {file.path.split("/").pop()}
                    </span>
                  </button>
                  <button onClick={() => void closeFile(file)} aria-label={`Close ${file.path}`}>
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
                    {current.language} · {lines} lines
                  </span>
                  <button
                    disabled={!dirty}
                    onClick={() =>
                      setFiles((items) =>
                        items.map((file) =>
                          file.path === current.path
                            ? { ...file, content: file.savedContent }
                            : file,
                        ),
                      )
                    }
                  >
                    <RotateCcw aria-hidden size={11} /> Revert
                  </button>
                  <button
                    onClick={() => useCodeGraphLive.getState().requestFocus(current.path)}
                    title="Show this file in the code graph"
                  >
                    <Network aria-hidden size={11} /> Graph
                  </button>
                  <button className="save-file" disabled={!dirty} onClick={() => void save()}>
                    <Save aria-hidden size={11} /> Save
                  </button>
                </div>
                <Suspense fallback={<div className="editor-loading">Loading syntax editor…</div>}>
                  <CodeEditor
                    path={current.path}
                    value={current.content}
                    onChange={(content) =>
                      setFiles((items) =>
                        items.map((file) =>
                          file.path === current.path ? { ...file, content } : file,
                        ),
                      )
                    }
                    onSave={() => void save()}
                  />
                </Suspense>
              </>
            ) : (
              <div className="artifact-empty">
                <File aria-hidden size={28} />
                <h2>Open a file</h2>
                <p>Browse, search, or choose a changed file. Saves are hash-checked and atomic.</p>
              </div>
            )}
            {status && (
              <div className="editor-status" role="status">
                {status}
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
  setExpanded,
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
  expanded: Set<string>;
  setExpanded: React.Dispatch<React.SetStateAction<Set<string>>>;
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
            onToggle={(event) => {
              const isOpen = event.currentTarget.open;
              setExpanded((current) => {
                if (isOpen === current.has(node.path)) return current;
                const next = new Set(current);
                if (isOpen) next.add(node.path);
                else next.delete(node.path);
                return next;
              });
            }}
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
                  setExpanded={setExpanded}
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

function gitPath(line: string): string {
  const path = line.slice(3).split(" -> ").pop()?.trim() ?? "";
  return path.replace(/^"|"$/g, "");
}
