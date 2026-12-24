import { create } from "zustand";
import { api, ApiError, backend, type WorkspaceTreeNode } from "../api/client";
import { isNotFound } from "../lib/apiErrors";
import { isSecretPath } from "../lib/secretFiles";
import { clearDraft, draftsUnder, setDraft } from "./unsavedDrafts";

/**
 * The files open in Code's editor, per workspace.
 *
 * They live here rather than in the Files tab because that tab unmounts: when
 * another tab of the side panel is chosen, when the panel closes, and when a
 * task in another folder opens. Tabs, cursor and unsaved edits all went with it.
 *
 * The file on disk is the truth, and the agent writes to it too. So an open file
 * is re-read when something says it may have changed. One with no edits of its
 * own simply shows the new text. One with unsaved edits keeps them and carries
 * the other version in `disk`, for its owner to choose between: neither is ever
 * overwritten without being asked.
 */
export interface OpenFile {
  path: string;
  content: string;
  savedContent: string;
  sha256: string;
  language: string;
  /** What is on disk now, when it changed under unsaved edits. */
  disk: DiskCopy | null;
}

export type DiskCopy = { deleted: false; content: string; sha256: string } | { deleted: true };

export type ExplorerView = "files" | "search" | "git";

export interface SearchMatch {
  path: string;
  line: number;
  preview: string;
}

export interface GitStatus {
  available: boolean;
  branch: string | null;
  status: string[];
  error: string | null;
}

/** What the explorer lists: the folder tree, Git's view, and instruction files. */
export interface Listing {
  entries: WorkspaceTreeNode[];
  /** The server stops listing at its cap, so some files are not shown. */
  truncated: boolean;
  git: GitStatus;
  instructions: { path: string; content: string }[];
}

export interface WorkspaceView {
  files: OpenFile[];
  active: string | null;
  explorer: ExplorerView;
  expanded: ReadonlySet<string>;
  listing: Listing | null;
  query: string;
  /** Null until a search has been run. */
  search: { query: string; matches: SearchMatch[] } | null;
}

/** A file something else in Flow asked the editor to show, and where in it. */
export interface FileRequest {
  workspaceId: string;
  path: string;
  line: number | null;
  /** Distinguishes two requests for the same place. */
  nonce: number;
}

const EMPTY_VIEW: WorkspaceView = {
  files: [],
  active: null,
  explorer: "files",
  expanded: new Set(),
  listing: null,
  query: "",
  search: null,
};

/** The hash the server gives a file that does not exist, so a save creates it. */
const EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855";
/** backend/app/api_v1.py workspace_tree: entries listed at most. */
const TREE_LIMIT = 2_000;
/** Folders opened below the listed depth are read one by one, at most this many. */
const MAX_DEEP_FOLDERS = 40;

interface WorkspaceFilesState {
  byWorkspace: Record<string, WorkspaceView>;
  request: FileRequest | null;
}

export const useWorkspaceFiles = create<WorkspaceFilesState>(() => ({
  byWorkspace: {},
  request: null,
}));

export function workspaceView(workspaceId: string | undefined): WorkspaceView {
  if (!workspaceId) return EMPTY_VIEW;
  return useWorkspaceFiles.getState().byWorkspace[workspaceId] ?? EMPTY_VIEW;
}

export function patchWorkspace(
  workspaceId: string,
  patch: Partial<WorkspaceView> | ((view: WorkspaceView) => Partial<WorkspaceView>),
): void {
  useWorkspaceFiles.setState((state) => {
    const view = state.byWorkspace[workspaceId] ?? EMPTY_VIEW;
    const next = typeof patch === "function" ? patch(view) : patch;
    return { byWorkspace: { ...state.byWorkspace, [workspaceId]: { ...view, ...next } } };
  });
}

export function isDirty(file: OpenFile): boolean {
  return file.content !== file.savedContent;
}

function draftKey(workspaceId: string, path: string): string {
  return `file:${workspaceId}:${path}`;
}

/** Keep the stored draft in step with a file's text. */
function noteDraft(workspaceId: string, file: OpenFile): void {
  const key = draftKey(workspaceId, file.path);
  if (isDirty(file) || file.disk) {
    setDraft(key, file.content, file.sha256, { secret: isSecretPath(file.path) });
  } else clearDraft(key);
}

function changeFile(
  workspaceId: string,
  path: string,
  change: (file: OpenFile) => OpenFile | null,
): void {
  const before = workspaceView(workspaceId).files.find((file) => file.path === path);
  if (!before) return;
  const after = change(before);
  if (after === before) return;
  if (after) {
    patchWorkspace(workspaceId, (view) => ({
      files: view.files.map((file) => (file.path === path ? after : file)),
    }));
    noteDraft(workspaceId, after);
  } else {
    closeFile(workspaceId, path);
  }
}

let nonce = 0;

/** Ask the editor to show a file, at a line when one is known. */
export function requestFile(workspaceId: string, path: string, line: number | null = null): void {
  nonce += 1;
  useWorkspaceFiles.setState({ request: { workspaceId, path, line, nonce } });
}

/** Open a file, or bring its tab forward. Throws what the server said if it cannot be read. */
export async function openFile(workspaceId: string, path: string): Promise<void> {
  if (!workspaceView(workspaceId).files.some((file) => file.path === path)) {
    const value = await backend.readFile(workspaceId, path);
    patchWorkspace(workspaceId, (view) =>
      view.files.some((file) => file.path === path)
        ? {}
        : { files: [...view.files, { ...value, path, savedContent: value.content, disk: null }] },
    );
  }
  patchWorkspace(workspaceId, { active: path });
}

export function editFile(workspaceId: string, path: string, content: string): void {
  changeFile(workspaceId, path, (file) => (file.content === content ? file : { ...file, content }));
}

export function closeFile(workspaceId: string, path: string): void {
  patchWorkspace(workspaceId, (view) => {
    const index = view.files.findIndex((file) => file.path === path);
    if (index < 0) return {};
    const files = view.files.filter((file) => file.path !== path);
    return {
      files,
      active:
        view.active === path ? (files[index]?.path ?? files[index - 1]?.path ?? null) : view.active,
    };
  });
  clearDraft(draftKey(workspaceId, path));
}

/** Whether `path` is `parent` or something inside it. */
function within(path: string, parent: string): boolean {
  return path === parent || path.startsWith(`${parent}/`);
}

/** Close the tabs of a file, or of everything in a folder, that is gone. */
export function closeUnder(workspaceId: string, parent: string): void {
  for (const file of workspaceView(workspaceId).files) {
    if (within(file.path, parent)) closeFile(workspaceId, file.path);
  }
}

/** Unsaved files at `parent` or inside it. */
export function unsavedUnder(workspaceId: string, parent: string): string[] {
  return workspaceView(workspaceId)
    .files.filter((file) => within(file.path, parent) && isDirty(file))
    .map((file) => file.path);
}

/**
 * Point open tabs at a renamed file or folder. A tab still on the old path
 * would recreate the file under its former name on the next save.
 */
export function renameUnder(workspaceId: string, from: string, to: string): void {
  const moved = (path: string) => (within(path, from) ? to + path.slice(from.length) : path);
  const view = workspaceView(workspaceId);
  for (const file of view.files) {
    if (within(file.path, from)) clearDraft(draftKey(workspaceId, file.path));
  }
  patchWorkspace(workspaceId, {
    files: view.files.map((file) =>
      within(file.path, from) ? { ...file, path: moved(file.path) } : file,
    ),
    active: view.active === null ? null : moved(view.active),
    expanded: new Set([...view.expanded].map(moved)),
  });
  for (const file of workspaceView(workspaceId).files) {
    if (within(file.path, to)) noteDraft(workspaceId, file);
  }
}

/** What a save did: written, or refused because the file changed on disk. */
export type SaveResult = "saved" | "changed-on-disk" | "nothing-to-save";

export async function saveFile(workspaceId: string, path: string): Promise<SaveResult> {
  const file = workspaceView(workspaceId).files.find((item) => item.path === path);
  if (!file) return "nothing-to-save";
  // Two versions and no answer yet: saving here would pick one unasked.
  if (file.disk) return "changed-on-disk";
  if (!isDirty(file)) return "nothing-to-save";
  const sent = file.content;
  try {
    const result = await backend.saveFile(workspaceId, {
      path,
      content: sent,
      expected_sha256: file.sha256,
    });
    // What was typed while the save was under way is still unsaved.
    changeFile(workspaceId, path, (current) => ({
      ...current,
      savedContent: sent,
      sha256: result.sha256,
      // The folder's watcher can report this very save before it has answered.
      disk:
        current.disk && !current.disk.deleted && current.disk.sha256 === result.sha256
          ? null
          : current.disk,
    }));
    return "saved";
  } catch (cause) {
    if (!(cause instanceof ApiError) || cause.status !== 409) throw cause;
    await syncOpenFiles(workspaceId, new Set([path]));
    const now = workspaceView(workspaceId).files.find((item) => item.path === path);
    if (now?.disk) return "changed-on-disk";
    throw cause;
  }
}

/** Take the version on disk; the unsaved edits are dropped. */
export function takeDiskVersion(workspaceId: string, path: string): void {
  changeFile(workspaceId, path, (file) => {
    if (!file.disk) return file;
    if (file.disk.deleted) return null;
    const { content, sha256 } = file.disk;
    return { ...file, content, savedContent: content, sha256, disk: null };
  });
}

/** Keep the unsaved edits; the next save replaces what is on disk now. */
export function keepMyVersion(workspaceId: string, path: string): void {
  changeFile(workspaceId, path, (file) => {
    if (!file.disk) return file;
    return file.disk.deleted
      ? { ...file, savedContent: "", sha256: EMPTY_SHA256, disk: null }
      : { ...file, savedContent: file.disk.content, sha256: file.disk.sha256, disk: null };
  });
}

/** One check of the disk at a time per workspace, so an older read cannot land last. */
const checks = new Map<string, Promise<unknown>>();

/**
 * Re-read open files (all of them, or only `paths`) and fold in what changed.
 * Returns the files that are gone and whose tabs were closed.
 */
export function syncOpenFiles(
  workspaceId: string,
  paths?: ReadonlySet<string> | null,
): Promise<string[]> {
  const run = async () => {
    const closed: string[] = [];
    const targets = workspaceView(workspaceId).files.filter(
      (file) => !paths || paths.has(file.path),
    );
    await Promise.all(
      targets.map(async ({ path, sha256: askedAt }) => {
        let next: { content: string; sha256: string } | null;
        try {
          next = await backend.readFile(workspaceId, path);
        } catch (cause) {
          // Unreadable for the moment is not deleted: leave the tab as it is.
          if (!isNotFound(cause)) return;
          next = null;
        }
        changeFile(workspaceId, path, (file) => {
          // Saved while this was being read: the save is the newer truth.
          if (file.sha256 !== askedAt) return file;
          if (!next) {
            if (isDirty(file))
              return file.disk?.deleted ? file : { ...file, disk: { deleted: true } };
            closed.push(path);
            return null;
          }
          if (next.sha256 === file.sha256) return file.disk ? { ...file, disk: null } : file;
          const { content, sha256 } = next;
          if (!isDirty(file) || content === file.content) {
            return { ...file, content, savedContent: content, sha256, disk: null };
          }
          return { ...file, disk: { deleted: false, content, sha256 } };
        });
      }),
    );
    return closed;
  };
  const next = (checks.get(workspaceId) ?? Promise.resolve()).then(run, run);
  checks.set(workspaceId, next);
  return next;
}

/**
 * Reopen the files that had unsaved edits when Flow was last closed. Returns
 * how many came back. Each is compared with the disk first, so an edit made on
 * a version that has since changed comes back as a choice, not as an overwrite.
 */
export async function restoreUnsavedFiles(workspaceId: string): Promise<number> {
  let restored = 0;
  for (const [path, draft] of draftsUnder(draftKey(workspaceId, ""))) {
    if (workspaceView(workspaceId).files.some((file) => file.path === path)) continue;
    let file: OpenFile;
    try {
      const value = await backend.readFile(workspaceId, path);
      if (value.content === draft.text) {
        clearDraft(draftKey(workspaceId, path));
        continue;
      }
      const same = draft.base === null || draft.base === value.sha256;
      file = {
        path,
        language: value.language,
        content: draft.text,
        savedContent: value.content,
        sha256: same ? value.sha256 : (draft.base ?? value.sha256),
        disk: same ? null : { deleted: false, content: value.content, sha256: value.sha256 },
      };
    } catch (cause) {
      if (!isNotFound(cause)) continue;
      file = {
        path,
        language: path.includes(".") ? (path.split(".").pop() ?? "text") : "text",
        content: draft.text,
        savedContent: "",
        sha256: draft.base ?? EMPTY_SHA256,
        disk: draft.base === EMPTY_SHA256 ? null : { deleted: true },
      };
    }
    let added = false;
    patchWorkspace(workspaceId, (view) => {
      if (view.files.some((item) => item.path === path)) return {};
      added = true;
      return { files: [...view.files, file], active: view.active ?? path };
    });
    if (added) restored += 1;
  }
  return restored;
}

function countNodes(nodes: WorkspaceTreeNode[]): number {
  return nodes.reduce((sum, node) => sum + 1 + countNodes(node.children ?? []), 0);
}

/** The first open folder whose contents were below the listed depth. */
function unreadFolder(
  nodes: WorkspaceTreeNode[],
  expanded: ReadonlySet<string>,
): WorkspaceTreeNode | null {
  for (const node of nodes) {
    if (node.kind !== "directory" || !expanded.has(node.path)) continue;
    if (!node.children) return node;
    const inside = unreadFolder(node.children, expanded);
    if (inside) return inside;
  }
  return null;
}

function withChildren(
  nodes: WorkspaceTreeNode[],
  path: string,
  children: WorkspaceTreeNode[],
): WorkspaceTreeNode[] {
  return nodes.map((node) => {
    if (node.kind !== "directory") return node;
    if (node.path === path) return { ...node, children };
    return path.startsWith(`${node.path}/`) && node.children
      ? { ...node, children: withChildren(node.children, path, children) }
      : node;
  });
}

function readFolder(workspaceId: string, path: string): Promise<{ entries: WorkspaceTreeNode[] }> {
  return api(
    `/workspaces/${encodeURIComponent(workspaceId)}/tree?depth=4&path=${encodeURIComponent(path)}`,
  );
}

/** Fill in open folders deeper than one listing reaches. */
async function readDeepFolders(
  workspaceId: string,
  entries: WorkspaceTreeNode[],
  expanded: ReadonlySet<string>,
): Promise<WorkspaceTreeNode[]> {
  let filled = entries;
  for (let count = 0; count < MAX_DEEP_FOLDERS; count += 1) {
    const folder = unreadFolder(filled, expanded);
    if (!folder) break;
    let children: WorkspaceTreeNode[] = [];
    try {
      children = (await readFolder(workspaceId, folder.path)).entries;
    } catch {
      // Gone or unreadable: shown as empty, and read again with the next listing.
    }
    filled = withChildren(filled, folder.path, children);
  }
  return filled;
}

const listings = new Map<string, number>();

/** Read the tree, Git status and instruction files again. */
export async function refreshListing(workspaceId: string): Promise<void> {
  const request = (listings.get(workspaceId) ?? 0) + 1;
  listings.set(workspaceId, request);
  const latest = () => listings.get(workspaceId) === request;
  const [tree, git, instructions] = await Promise.all([
    backend.workspaceTree(workspaceId),
    backend.git(workspaceId),
    backend.instructions(workspaceId),
  ]);
  if (!latest()) return;
  const entries = await readDeepFolders(
    workspaceId,
    tree.entries,
    workspaceView(workspaceId).expanded,
  );
  if (!latest()) return;
  patchWorkspace(workspaceId, {
    listing: {
      entries,
      truncated: countNodes(tree.entries) >= TREE_LIMIT,
      git,
      instructions: instructions.instructions,
    },
  });
}

/** Open or close a folder in the tree, reading what a listing did not reach. */
export function setExpanded(workspaceId: string, path: string, open: boolean): void {
  const view = workspaceView(workspaceId);
  if (view.expanded.has(path) === open) return;
  const expanded = new Set(view.expanded);
  if (open) expanded.add(path);
  else expanded.delete(path);
  patchWorkspace(workspaceId, { expanded });
  if (!open || !view.listing || !unreadFolder(view.listing.entries, expanded)) return;
  const request = listings.get(workspaceId);
  void readDeepFolders(workspaceId, view.listing.entries, expanded).then((entries) => {
    // A listing that started since reads the same folders itself.
    if (listings.get(workspaceId) !== request) return;
    patchWorkspace(workspaceId, (current) =>
      current.listing ? { listing: { ...current.listing, entries } } : {},
    );
  });
}

/** Show a folder in the tree: open it and every folder above it. */
export function revealFolder(workspaceId: string, path: string): void {
  patchWorkspace(workspaceId, { explorer: "files" });
  const parts = path.split("/").filter(Boolean);
  parts.forEach((_part, index) => {
    setExpanded(workspaceId, parts.slice(0, index + 1).join("/"), true);
  });
}
