import { act, fireEvent, render as renderBare, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, backend } from "../api/client";
import type { WorkspaceProfile } from "../api/types";
import { CodeWorkspace } from "./CodeWorkspace";
import { ConfirmProvider } from "./ConfirmDialog";
import { flushDrafts, reloadDrafts } from "../store/unsavedDrafts";
import { requestFile, useWorkspaceFiles } from "../store/workspaceFiles";
import { useSession } from "../store/session";

// Closing a file with unsaved edits asks before discarding them, and asking
// needs the provider that App mounts around the whole tree.
const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

vi.mock("./CodeEditor", () => ({
  CodeEditor: ({
    value,
    onChange,
    onSave,
    reveal,
  }: {
    value: string;
    onChange: (value: string) => void;
    onSave: () => void;
    reveal?: { line: number } | null;
  }) => (
    <textarea
      aria-label="Mock code editor"
      data-line={reveal?.line}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => {
        if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") onSave();
      }}
    />
  ),
}));

const workspace: WorkspaceProfile = {
  id: "workspace-1",
  name: "Flow",
  path: "C:\\Projects\\Flow",
  permission_mode: "supervised",
  execution_profile: "no_exec",
  trusted: false,
  research_enabled: false,
  permission_overrides: {},
};

/** What the editor shows when Flow is opened again: only what was stored. */
function openFlowAgain() {
  flushDrafts();
  reloadDrafts();
  useWorkspaceFiles.setState({ byWorkspace: {}, request: null });
}

describe("CodeWorkspace", () => {
  beforeEach(() => {
    reloadDrafts();
    localStorage.clear();
    openFlowAgain();
    useSession.setState({ artifacts: [], busy: false });
    vi.spyOn(backend, "workspaceTree").mockResolvedValue({
      root: workspace.path,
      entries: [{ name: "main.ts", path: "src/main.ts", kind: "file" }],
    });
    vi.spyOn(backend, "git").mockResolvedValue({
      available: true,
      branch: "main",
      status: [" M src/main.ts"],
      error: null,
    });
    vi.spyOn(backend, "instructions").mockResolvedValue({ instructions: [] });
    vi.spyOn(backend, "readFile").mockResolvedValue({
      path: "src/main.ts",
      content: "const state = 'old';\n",
      sha256: "before-hash",
      language: "typescript",
    });
    vi.spyOn(backend, "saveFile").mockResolvedValue({
      path: "src/main.ts",
      sha256: "after-hash",
      saved: true,
    });
  });

  it("opens, edits, and saves a file with its expected content hash", async () => {
    render(<CodeWorkspace workspace={workspace} />);

    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    const editor = await screen.findByLabelText("Mock code editor");
    fireEvent.change(editor, { target: { value: "const state = 'new';\n" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(backend.saveFile).toHaveBeenCalledWith("workspace-1", {
        path: "src/main.ts",
        content: "const state = 'new';\n",
        expected_sha256: "before-hash",
      }),
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Saved src/main.ts.");
  });

  it("creates a file at the workspace root and opens it", async () => {
    const create = vi
      .spyOn(backend, "createWorkspaceEntry")
      .mockResolvedValue({ path: "notes.md", kind: "file", created: true });
    vi.mocked(backend.readFile).mockResolvedValue({
      path: "notes.md",
      content: "",
      sha256: "empty-hash",
      language: "md",
    });
    render(<CodeWorkspace workspace={workspace} />);
    await screen.findByRole("button", { name: "Open main.ts" });

    fireEvent.click(screen.getByRole("button", { name: "New file" }));
    fireEvent.change(screen.getByLabelText("New file name"), {
      target: { value: "notes.md" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm name" }));

    await waitFor(() =>
      expect(create).toHaveBeenCalledWith("workspace-1", {
        path: "notes.md",
        kind: "file",
      }),
    );
    expect(await screen.findByLabelText("Mock code editor")).toBeInTheDocument();
  });

  it("renames a file and retargets its open tab", async () => {
    const rename = vi
      .spyOn(backend, "renameWorkspaceEntry")
      .mockResolvedValue({ path: "src/entry.ts", previous_path: "src/main.ts", renamed: true });
    vi.mocked(backend.workspaceTree).mockResolvedValue({
      root: workspace.path,
      entries: [{ name: "main.ts", path: "src/main.ts", kind: "file" }],
    });
    render(<CodeWorkspace workspace={workspace} />);

    // Open it first: a rename that leaves the tab pointing at the old path would
    // recreate the file under its former name on the next save.
    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    await screen.findByLabelText("Mock code editor");

    fireEvent.click(screen.getByRole("button", { name: "Rename main.ts" }));
    fireEvent.change(screen.getByLabelText("Rename main.ts"), {
      target: { value: "entry.ts" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm name" }));

    await waitFor(() =>
      expect(rename).toHaveBeenCalledWith("workspace-1", {
        path: "src/main.ts",
        new_path: "src/entry.ts",
      }),
    );
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("Renamed to src/entry.ts"),
    );
    fireEvent.change(screen.getByLabelText("Mock code editor"), {
      target: { value: "changed\n" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(backend.saveFile).toHaveBeenCalledWith(
        "workspace-1",
        expect.objectContaining({ path: "src/entry.ts" }),
      ),
    );
  });

  it("asks before deleting, and deletes nothing when the answer is no", async () => {
    const remove = vi.spyOn(backend, "deleteWorkspaceEntry");
    render(<CodeWorkspace workspace={workspace} />);
    await screen.findByRole("button", { name: "Open main.ts" });

    fireEvent.click(screen.getByRole("button", { name: "Delete main.ts" }));
    expect(await screen.findByText("Delete src/main.ts?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(remove).not.toHaveBeenCalled());
  });

  it("deletes a file once confirmed and closes its tab", async () => {
    const remove = vi
      .spyOn(backend, "deleteWorkspaceEntry")
      .mockResolvedValue({ path: "src/main.ts", kind: "file", removed: 1, deleted: true });
    render(<CodeWorkspace workspace={workspace} />);

    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    await screen.findByLabelText("Mock code editor");

    fireEvent.click(screen.getByRole("button", { name: "Delete main.ts" }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete" }));

    await waitFor(() => expect(remove).toHaveBeenCalledWith("workspace-1", "src/main.ts"));
    // The tab has to go with it; editing a deleted file would recreate it.
    await waitFor(() =>
      expect(screen.queryByLabelText("Mock code editor")).not.toBeInTheDocument(),
    );
  });

  it("warns that deleting a folder takes its contents", async () => {
    vi.mocked(backend.workspaceTree).mockResolvedValue({
      root: workspace.path,
      entries: [{ name: "src", path: "src", kind: "directory", children: [] }],
    });
    render(<CodeWorkspace workspace={workspace} />);

    fireEvent.click(await screen.findByRole("button", { name: "Delete src" }));

    expect(await screen.findByText("Delete src?")).toBeInTheDocument();
    expect(screen.getByText(/folder and everything inside it are removed/i)).toBeInTheDocument();
  });

  it("surfaces a refused path instead of reporting success", async () => {
    vi.spyOn(backend, "createWorkspaceEntry").mockRejectedValue(
      new Error("Path resolves outside the workspace root and was refused."),
    );
    render(<CodeWorkspace workspace={workspace} />);
    await screen.findByRole("button", { name: "Open main.ts" });

    fireEvent.click(screen.getByRole("button", { name: "New file" }));
    fireEvent.change(screen.getByLabelText("New file name"), {
      target: { value: "escape.txt" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm name" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "resolves outside the workspace root",
    );
  });

  it("does not pretend an editor exists without a registered workspace", () => {
    render(<CodeWorkspace />);
    expect(screen.getByText("No workspace selected")).toBeInTheDocument();
  });

  it("ignores a late response from the previously selected workspace", async () => {
    let resolveOld!: (value: {
      root: string;
      entries: { name: string; path: string; kind: "file" }[];
    }) => void;
    vi.mocked(backend.workspaceTree).mockImplementation((id) => {
      if (id === workspace.id) {
        return new Promise((resolve) => {
          resolveOld = resolve;
        });
      }
      return Promise.resolve({
        root: "C:\\Projects\\Second",
        entries: [{ name: "second.ts", path: "second.ts", kind: "file" }],
      });
    });
    const second = { ...workspace, id: "workspace-2", name: "Second" };
    const view = render(<CodeWorkspace workspace={workspace} />);

    view.rerender(<CodeWorkspace workspace={second} />);
    expect(await screen.findByRole("button", { name: "Open second.ts" })).toBeInTheDocument();
    resolveOld({
      root: workspace.path,
      entries: [{ name: "old.ts", path: "old.ts", kind: "file" }],
    });

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Open old.ts" })).not.toBeInTheDocument(),
    );
  });

  /** Open main.ts and type in it. */
  async function edit(text = "const state = 'mine';\n") {
    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    fireEvent.change(await screen.findByLabelText("Mock code editor"), { target: { value: text } });
  }

  const onDisk = (content: string, sha256: string) =>
    vi
      .mocked(backend.readFile)
      .mockResolvedValue({ path: "src/main.ts", content, sha256, language: "ts" });

  // The Files tab unmounts whenever another tab of the panel is chosen, and it
  // used to take open tabs and unsaved edits with it, saying nothing.
  it("keeps open files and unsaved edits while another tab is shown", async () => {
    const { unmount } = render(<CodeWorkspace workspace={workspace} />);
    await edit();
    unmount();

    render(<CodeWorkspace workspace={workspace} />);

    expect(screen.getByLabelText("Mock code editor")).toHaveValue("const state = 'mine';\n");
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("keeps each workspace's files apart", async () => {
    const view = render(<CodeWorkspace workspace={workspace} />);
    await edit();

    view.rerender(<CodeWorkspace workspace={{ ...workspace, id: "workspace-2" }} />);
    await waitFor(() => expect(backend.workspaceTree).toHaveBeenCalledWith("workspace-2"));
    expect(screen.queryByLabelText("Mock code editor")).not.toBeInTheDocument();

    view.rerender(<CodeWorkspace workspace={workspace} />);
    expect(screen.getByLabelText("Mock code editor")).toHaveValue("const state = 'mine';\n");
  });

  it("brings unsaved edits back after Flow is closed and opened again", async () => {
    const { unmount } = render(<CodeWorkspace workspace={workspace} />);
    await edit();
    unmount();
    openFlowAgain();

    render(<CodeWorkspace workspace={workspace} />);

    expect(await screen.findByLabelText("Mock code editor")).toHaveValue("const state = 'mine';\n");
    expect(screen.getByRole("status")).toHaveTextContent("Restored unsaved edits in 1 file.");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(backend.saveFile).toHaveBeenCalled());
    // Saved, so there is nothing to bring back a second time.
    await waitFor(() => expect(screen.getByRole("button", { name: "Save" })).toBeDisabled());
    openFlowAgain();
    expect(Object.keys(localStorage).filter((key) => key.startsWith("flow:unsaved:"))).toEqual([]);
  });

  const agentWrote = (id: string) =>
    act(() =>
      useSession.setState((state) => ({
        artifacts: [
          { id, kind: "file_checkpoint", metadata: { path: "src/main.ts" } } as never,
          ...state.artifacts,
        ],
      })),
    );

  it("shows what the agent wrote in an open file that has no edits", async () => {
    render(<CodeWorkspace workspace={workspace} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    await screen.findByLabelText("Mock code editor");
    const treeReads = vi.mocked(backend.workspaceTree).mock.calls.length;

    onDisk("const state = 'agent';\n", "agent-hash");
    agentWrote("c1");
    agentWrote("c2");

    await waitFor(
      () =>
        expect(screen.getByLabelText("Mock code editor")).toHaveValue("const state = 'agent';\n"),
      { timeout: 3_000 },
    );
    // Two writes close together are read once.
    expect(vi.mocked(backend.workspaceTree).mock.calls.length).toBe(treeReads + 1);
  });

  // Undoing a whole turn (TurnReportCard) names no file: it may have touched any.
  it("re-reads everything after a whole turn is undone, which names no file", async () => {
    render(<CodeWorkspace workspace={workspace} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    await screen.findByLabelText("Mock code editor");
    onDisk("const state = 'before the turn';\n", "undone-hash");
    vi.mocked(backend.workspaceTree).mockResolvedValue({
      root: workspace.path,
      entries: [{ name: "restored.ts", path: "restored.ts", kind: "file" }],
    });
    const gitReads = vi.mocked(backend.git).mock.calls.length;

    act(
      () =>
        void window.dispatchEvent(
          new CustomEvent("flow:file-reverted", {
            detail: { status: "rolled_back", run_id: "run-1", restored: 1, removed: [] },
          }),
        ),
    );

    expect(
      await screen.findByRole("button", { name: "Open restored.ts" }, { timeout: 3_000 }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Mock code editor")).toHaveValue(
      "const state = 'before the turn';\n",
    );
    expect(vi.mocked(backend.git).mock.calls.length).toBe(gitReads + 1);
  });

  it("never replaces unsaved edits with a change from disk, and offers both", async () => {
    render(<CodeWorkspace workspace={workspace} />);
    await edit();
    onDisk("const state = 'agent';\n", "agent-hash");
    act(() => void window.dispatchEvent(new Event("flow:file-reverted")));

    const bar = await screen.findByRole("alert", undefined, { timeout: 3_000 });
    expect(bar).toHaveTextContent("changed on disk while it had unsaved edits");
    expect(screen.getByLabelText("Mock code editor")).toHaveValue("const state = 'mine';\n");
    // Saving now would pick a version without being asked to.
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    fireEvent.click(screen.getByRole("button", { name: "Keep my edits" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(backend.saveFile).toHaveBeenLastCalledWith("workspace-1", {
        path: "src/main.ts",
        content: "const state = 'mine';\n",
        expected_sha256: "agent-hash",
      }),
    );
  });

  it("explains a refused save and can take the version on disk", async () => {
    render(<CodeWorkspace workspace={workspace} />);
    await edit();
    onDisk("const state = 'agent';\n", "agent-hash");
    vi.mocked(backend.saveFile).mockRejectedValue(
      new ApiError("File changed since it was opened.", 409, null, null, null),
    );

    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("changed on disk");
    fireEvent.click(screen.getByRole("button", { name: "Load the new version" }));
    expect(screen.getByLabelText("Mock code editor")).toHaveValue("const state = 'agent';\n");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("keeps what was typed while a save was under way as unsaved", async () => {
    let finish!: (value: { path: string; sha256: string; saved: boolean }) => void;
    vi.mocked(backend.saveFile).mockReturnValue(new Promise((resolve) => (finish = resolve)));
    render(<CodeWorkspace workspace={workspace} />);
    await edit("first\n");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    fireEvent.change(screen.getByLabelText("Mock code editor"), { target: { value: "second\n" } });

    await act(async () => finish({ path: "src/main.ts", sha256: "after-hash", saved: true }));

    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
    expect(screen.getByLabelText("Mock code editor")).toHaveValue("second\n");
  });

  // The code map asks before this tab exists; an event had nobody to hear it.
  it("opens a file that was asked for before it was mounted, at its line", async () => {
    requestFile("workspace-1", "src/main.ts", 12);

    render(<CodeWorkspace workspace={workspace} />);

    expect(await screen.findByLabelText("Mock code editor")).toHaveAttribute("data-line", "12");
    expect(useWorkspaceFiles.getState().request).toBeNull();
  });

  it("opens a search result at its line, and says when nothing matches", async () => {
    const search = vi.spyOn(backend, "searchWorkspace").mockResolvedValue({
      matches: [{ path: "src/main.ts", line: 7, preview: "const state" }],
    });
    render(<CodeWorkspace workspace={workspace} />);
    fireEvent.click(screen.getByRole("tab", { name: "Search" }));
    const field = screen.getByLabelText("Search workspace");
    fireEvent.change(field, { target: { value: "state" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.click(await screen.findByText("src/main.ts:7"));
    expect(await screen.findByLabelText("Mock code editor")).toHaveAttribute("data-line", "7");

    search.mockResolvedValue({ matches: [] });
    fireEvent.change(field, { target: { value: "zebra" } });
    fireEvent.keyDown(field, { key: "Enter" });
    expect(await screen.findByText(/Nothing in this folder contains “zebra”/)).toBeInTheDocument();
  });

  it("does not offer to open a file Git says was deleted", async () => {
    vi.mocked(backend.git).mockResolvedValue({
      available: true,
      branch: "main",
      status: [" D src/old.ts", "?? docs/"],
      error: null,
    });
    vi.mocked(backend.workspaceTree).mockResolvedValue({
      root: workspace.path,
      entries: [{ name: "docs", path: "docs", kind: "directory", children: [] }],
    });
    render(<CodeWorkspace workspace={workspace} />);
    fireEvent.click(await screen.findByRole("tab", { name: "Source control" }));

    expect(await screen.findByRole("button", { name: /src\/old\.ts/ })).toBeDisabled();
    // A new folder is named without its files, so it opens in the tree.
    fireEvent.click(screen.getByRole("button", { name: /docs\// }));
    expect(screen.getByRole("tab", { name: "Files" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Empty folder")).toBeInTheDocument();
    expect(backend.readFile).not.toHaveBeenCalled();
  });

  it("says why a file cannot be shown", async () => {
    vi.mocked(backend.readFile).mockRejectedValue(
      new ApiError("file_too_large", 413, null, null, null),
    );
    render(<CodeWorkspace workspace={workspace} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open main.ts" }));
    expect(await screen.findByRole("status")).toHaveTextContent("src/main.ts is over 2 MB");
  });

  it("supports arrow, Home, and End navigation across explorer tabs", () => {
    render(<CodeWorkspace workspace={workspace} />);
    const tabs = screen.getAllByRole("tab");

    expect(tabs).toHaveLength(3);
    expect(tabs[0]).toHaveAttribute("tabindex", "0");
    expect(tabs[0]).toHaveAttribute("aria-controls", "explorer-panel-files");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", tabs[0].id);
    fireEvent.keyDown(tabs[0], { key: "ArrowLeft" });
    expect(tabs[2]).toHaveFocus();
    expect(tabs[2]).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toHaveAttribute("aria-labelledby", tabs[2].id);

    fireEvent.keyDown(tabs[2], { key: "Home" });
    expect(tabs[0]).toHaveFocus();
    expect(tabs[0]).toHaveAttribute("aria-selected", "true");

    fireEvent.keyDown(tabs[0], { key: "End" });
    expect(tabs[2]).toHaveFocus();
    expect(tabs[2]).toHaveAttribute("aria-selected", "true");
  });
});
