import {
  fireEvent,
  render as renderBare,
  screen,
  waitFor,
} from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { WorkspaceProfile } from "../api/types";
import { CodeWorkspace } from "./CodeWorkspace";
import { ConfirmProvider } from "./ConfirmDialog";

// Closing a file with unsaved edits asks before discarding them, and asking
// needs the provider that App mounts around the whole tree.
const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

vi.mock("./CodeEditor", () => ({
  CodeEditor: ({
    value,
    onChange,
    onSave,
  }: {
    value: string;
    onChange: (value: string) => void;
    onSave: () => void;
  }) => (
    <textarea
      aria-label="Mock code editor"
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
  name: "open Friday",
  path: "C:\\Projects\\open Friday",
  permission_mode: "supervised",
  execution_profile: "no_exec",
  trusted: false,
  research_enabled: false,
  permission_overrides: {},
};

describe("CodeWorkspace", () => {
  beforeEach(() => {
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
    fireEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() =>
      expect(backend.saveFile).toHaveBeenCalledWith("workspace-1", {
        path: "src/main.ts",
        content: "const state = 'new';\n",
        expected_sha256: "before-hash",
      })
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Saved src/main.ts atomically.");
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
      })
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
      })
    );
    await waitFor(() =>
      expect(screen.getByRole("status")).toHaveTextContent("Renamed to src/entry.ts")
    );
    fireEvent.change(screen.getByLabelText("Mock code editor"), {
      target: { value: "changed\n" },
    });
    fireEvent.click(screen.getByRole("button", { name: /save/i }));
    await waitFor(() =>
      expect(backend.saveFile).toHaveBeenCalledWith(
        "workspace-1",
        expect.objectContaining({ path: "src/entry.ts" })
      )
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

    await waitFor(() =>
      expect(remove).toHaveBeenCalledWith("workspace-1", "src/main.ts")
    );
    // The tab has to go with it; editing a deleted file would recreate it.
    await waitFor(() =>
      expect(screen.queryByLabelText("Mock code editor")).not.toBeInTheDocument()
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
    expect(
      screen.getByText(/folder and everything inside it are removed/i)
    ).toBeInTheDocument();
  });

  it("surfaces a refused path instead of reporting success", async () => {
    vi.spyOn(backend, "createWorkspaceEntry").mockRejectedValue(
      new Error("Path resolves outside the workspace root and was refused.")
    );
    render(<CodeWorkspace workspace={workspace} />);
    await screen.findByRole("button", { name: "Open main.ts" });

    fireEvent.click(screen.getByRole("button", { name: "New file" }));
    fireEvent.change(screen.getByLabelText("New file name"), {
      target: { value: "escape.txt" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm name" }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "resolves outside the workspace root"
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
      expect(screen.queryByRole("button", { name: "Open old.ts" })).not.toBeInTheDocument()
    );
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
