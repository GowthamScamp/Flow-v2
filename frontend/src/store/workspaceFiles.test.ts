import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api, backend, type WorkspaceTreeNode } from "../api/client";
import type { Bootstrap } from "../api/types";
import { useApp } from "./app";
import {
  draftsUnder,
  flushDrafts,
  forgetTaskDrafts,
  getDraft,
  reloadDrafts,
  setDraft,
} from "./unsavedDrafts";
import {
  closeFile,
  editFile,
  openFile,
  refreshListing,
  renameUnder,
  restoreUnsavedFiles,
  saveFile,
  setExpanded,
  syncOpenFiles,
  useWorkspaceFiles,
  workspaceView,
} from "./workspaceFiles";

vi.mock("../api/client", async (original) => ({
  ...(await original<typeof import("../api/client")>()),
  api: vi.fn(),
  backend: {
    readFile: vi.fn(),
    saveFile: vi.fn(),
    workspaceTree: vi.fn(),
    git: vi.fn(async () => ({ available: false, branch: null, status: [], error: null })),
    instructions: vi.fn(async () => ({ instructions: [] })),
  },
}));

const disk = new Map<string, string>();
const missing = () => new ApiError("file_not_found", 404, null, null, null);

/** A new window: the drafts stored on disk are all that is left. */
function restart() {
  flushDrafts();
  reloadDrafts();
  useWorkspaceFiles.setState({ byWorkspace: {}, request: null });
}

const file = (path: string) => workspaceView("w").files.find((item) => item.path === path);

beforeEach(() => {
  reloadDrafts();
  localStorage.clear();
  useWorkspaceFiles.setState({ byWorkspace: {}, request: null });
  disk.clear();
  disk.set("a.ts", "one");
  disk.set("b.ts", "two");
  vi.mocked(backend.readFile).mockImplementation(async (_id, path) => {
    const content = disk.get(path);
    if (content === undefined) throw missing();
    return { path, content, sha256: `hash:${content}`, language: "ts" };
  });
  vi.mocked(backend.saveFile).mockImplementation(async (_id, { path, content }) => {
    disk.set(path, content);
    return { path, sha256: `hash:${content}`, saved: true };
  });
});

describe("open files", () => {
  it("moves to the next tab when the one on screen closes", async () => {
    await openFile("w", "a.ts");
    await openFile("w", "b.ts");
    await openFile("w", "a.ts");
    closeFile("w", "a.ts");
    expect(workspaceView("w").active).toBe("b.ts");
    closeFile("w", "b.ts");
    expect(workspaceView("w").active).toBeNull();
  });

  it("closes a clean file that was deleted, and keeps one with unsaved edits", async () => {
    await openFile("w", "a.ts");
    await openFile("w", "b.ts");
    editFile("w", "b.ts", "two, edited");
    disk.clear();
    expect(await syncOpenFiles("w")).toEqual(["a.ts"]);
    expect(file("a.ts")).toBeUndefined();
    expect(file("b.ts")).toMatchObject({ content: "two, edited", disk: { deleted: true } });
  });

  it("does not take a server that cannot answer for a deleted file", async () => {
    await openFile("w", "a.ts");
    vi.mocked(backend.readFile).mockRejectedValue(new TypeError("Failed to fetch"));
    expect(await syncOpenFiles("w")).toEqual([]);
    expect(file("a.ts")).toMatchObject({ content: "one", disk: null });
  });

  it("does not put back the text from before a save that finished during the check", async () => {
    await openFile("w", "a.ts");
    editFile("w", "a.ts", "edited");
    let answer!: (value: Awaited<ReturnType<typeof backend.readFile>>) => void;
    vi.mocked(backend.readFile).mockReturnValueOnce(new Promise((done) => (answer = done)));
    const checking = syncOpenFiles("w");
    await vi.waitFor(() => expect(backend.readFile).toHaveBeenCalledTimes(2));
    await saveFile("w", "a.ts");
    answer({ path: "a.ts", content: "one", sha256: "hash:one", language: "ts" });
    await checking;
    expect(file("a.ts")).toMatchObject({ content: "edited", savedContent: "edited", disk: null });
  });

  it("takes an edit back as a choice when the file changed while Flow was closed", async () => {
    await openFile("w", "a.ts");
    editFile("w", "a.ts", "mine");
    restart();
    disk.set("a.ts", "theirs");
    expect(await restoreUnsavedFiles("w")).toBe(1);
    expect(file("a.ts")).toMatchObject({
      content: "mine",
      disk: { deleted: false, content: "theirs" },
    });
    expect(await saveFile("w", "a.ts")).toBe("changed-on-disk");
    expect(disk.get("a.ts")).toBe("theirs");
  });

  it("moves an unsaved draft with a renamed folder", async () => {
    disk.set("src/a.ts", "x");
    await openFile("w", "src/a.ts");
    editFile("w", "src/a.ts", "y");
    renameUnder("w", "src", "lib");
    expect(workspaceView("w").active).toBe("lib/a.ts");
    expect(draftsUnder("file:w:").map(([path]) => path)).toEqual(["lib/a.ts"]);
  });

  it("stores nothing when history is switched off, and still keeps the edit", async () => {
    useApp.setState({
      bootstrap: { settings: { privacy: { retain_history: false } } } as unknown as Bootstrap,
    });
    await openFile("w", "a.ts");
    editFile("w", "a.ts", "private");
    flushDrafts();
    expect(Object.keys(localStorage)).toEqual([]);
    expect(file("a.ts")?.content).toBe("private");
    useApp.setState({ bootstrap: null });
  });

  it("removes what was stored when history is switched off", async () => {
    await openFile("w", "a.ts");
    editFile("w", "a.ts", "private");
    flushDrafts();
    expect(Object.keys(localStorage)).toHaveLength(1);
    useApp.setState({
      bootstrap: { settings: { privacy: { retain_history: false } } } as unknown as Bootstrap,
    });
    expect(Object.keys(localStorage)).toEqual([]);
    expect(file("a.ts")?.content).toBe("private");
    useApp.setState({ bootstrap: null });
  });

  it("forgets an edit nobody came back to for a month", () => {
    localStorage.setItem(
      "flow:unsaved:file:w:old.ts",
      JSON.stringify({ text: "x", base: null, at: Date.now() - 40 * 24 * 3600 * 1000 }),
    );
    localStorage.setItem("flow:unsaved:file:w:broken.ts", "not json");
    reloadDrafts();
    setDraft("file:w:new.ts", "y");
    expect(draftsUnder("file:w:").map(([path]) => path)).toEqual(["new.ts"]);
    flushDrafts();
    expect(Object.keys(localStorage)).toEqual(["flow:unsaved:file:w:new.ts"]);
  });
});

/** The server lists four levels; a folder below them came back with no contents. */
describe("folders deeper than one listing", () => {
  const folder = (path: string, children?: WorkspaceTreeNode[]): WorkspaceTreeNode => ({
    name: path.split("/").pop() ?? path,
    path,
    kind: "directory",
    ...(children ? { children } : {}),
  });

  it("reads one when it is opened, and again with the next listing", async () => {
    vi.mocked(backend.workspaceTree).mockResolvedValue({
      root: "C:/w",
      entries: [folder("a", [folder("a/b")])],
    });
    vi.mocked(api).mockResolvedValue({
      entries: [{ name: "deep.ts", path: "a/b/deep.ts", kind: "file" }],
    });
    await refreshListing("w");
    setExpanded("w", "a", true);
    expect(api).not.toHaveBeenCalled();
    setExpanded("w", "a/b", true);

    const deep = () => workspaceView("w").listing?.entries[0].children?.[0].children;
    await vi.waitFor(() => expect(deep()).toHaveLength(1));
    expect(api).toHaveBeenCalledWith("/workspaces/w/tree?depth=4&path=a%2Fb");

    await refreshListing("w");
    expect(deep()).toHaveLength(1);
  });
});

describe("what is never copied to storage", () => {
  const stored = () => Object.values({ ...localStorage }).join("\n");

  it("keeps edits to a file with secrets in this window only", async () => {
    disk.set(".env", "TOKEN=old");
    await openFile("w", ".env");
    editFile("w", ".env", "TOKEN=typed-secret");
    flushDrafts();

    expect(file(".env")?.content).toBe("TOKEN=typed-secret");
    expect(stored()).not.toContain("typed-secret");

    await openFile("w", "a.ts");
    editFile("w", "a.ts", "plain edit");
    flushDrafts();
    expect(stored()).toContain("plain edit");
  });

  it("takes a deleted task's drafts out of storage, and keeps them for an Undo", () => {
    setDraft("canvas:c1", "draft of the deleted task", null, { task: "t1" });
    setDraft("canvas:c2", "draft of another task", null, { task: "t2" });
    flushDrafts();
    expect(stored()).toContain("draft of the deleted task");

    forgetTaskDrafts("t1");

    expect(stored()).not.toContain("draft of the deleted task");
    expect(stored()).toContain("draft of another task");
    expect(getDraft("canvas:c1")?.text).toBe("draft of the deleted task");

    // Undone, and edited again: it is a draft like any other.
    setDraft("canvas:c1", "edited after the Undo", null, { task: "t1" });
    flushDrafts();
    expect(stored()).toContain("edited after the Undo");
  });
});

it("does not take a file's own save for a change made elsewhere", async () => {
  await openFile("w", "a.ts");
  editFile("w", "a.ts", "first");
  let answer: () => void = () => undefined;
  vi.mocked(backend.saveFile).mockImplementationOnce(async (_id, { path, content }) => {
    disk.set(path, content);
    await new Promise<void>((resolve) => (answer = resolve));
    return { path, sha256: `hash:${content}`, saved: true };
  });
  const saving = saveFile("w", "a.ts");
  editFile("w", "a.ts", "first, and more");
  // The folder's watcher reports the save before the save has answered.
  await syncOpenFiles("w");
  answer();
  await saving;

  expect(file("a.ts")).toMatchObject({ content: "first, and more", disk: null });
  expect(await saveFile("w", "a.ts")).toBe("saved");
  expect(disk.get("a.ts")).toBe("first, and more");
});
