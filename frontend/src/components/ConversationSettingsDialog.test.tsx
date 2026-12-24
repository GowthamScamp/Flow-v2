import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { useSession } from "../store/session";
import { ConversationSettingsDialog } from "./ConversationSettingsDialog";

vi.mock("../api/client", () => ({
  backend: {
    session: vi.fn(async () => ({ id: "s1", mode: "work", title: "Plan", settings: null })),
    projects: vi.fn(async () => []),
    updateSession: vi.fn(async () => ({})),
    exportSessionMarkdown: vi.fn(async () => "# Plan"),
    exportSessionJson: vi.fn(async () => ({ format: "flow/1" })),
    exportSessionDocument: vi.fn(async () => new Blob(["file"], { type: "application/pdf" })),
  },
}));

describe("ConversationSettingsDialog", () => {
  const resumeSession = vi.fn();

  beforeEach(() => {
    resumeSession.mockReset();
    vi.mocked(backend.updateSession).mockClear();
    useSession.setState({ sessionId: "s1", mode: "work", busy: false, resumeSession });
  });

  async function openAndSave() {
    render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
    fireEvent.change(await screen.findByLabelText("Instructions for this task"), {
      target: { value: "Answer briefly." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(backend.updateSession).toHaveBeenCalled());
    await act(async () => undefined);
  }

  it("applies a change at once when nothing runs", async () => {
    await openAndSave();
    expect(resumeSession).toHaveBeenCalledWith("s1");
  });

  it("applies a change made during a reply when that reply ends", async () => {
    // It says so beside Save, and nothing did it: the old instructions stayed
    // in use until the task was opened again.
    useSession.setState({ busy: true });
    await openAndSave();
    expect(resumeSession).not.toHaveBeenCalled();

    act(() => useSession.setState({ busy: false }));

    await waitFor(() => expect(resumeSession).toHaveBeenCalledWith("s1"));
  });

  it("does not pull another task's connection when this one was left", async () => {
    useSession.setState({ busy: true });
    await openAndSave();
    act(() => useSession.setState({ sessionId: "s2", busy: false }));
    await new Promise((resolve) => setTimeout(resolve, 5));

    expect(resumeSession).not.toHaveBeenCalled();
  });

  describe("export", () => {
    const saved: { name: string; type: string }[] = [];

    beforeEach(() => {
      saved.length = 0;
      vi.mocked(backend.exportSessionDocument).mockClear();
      let type = "";
      vi.stubGlobal(
        "URL",
        Object.assign(URL, {
          createObjectURL: vi.fn((blob: Blob) => ((type = blob.type), "blob:x")),
          revokeObjectURL: vi.fn(),
        }),
      );
      vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
        this: HTMLAnchorElement,
      ) {
        saved.push({ name: this.download, type });
      });
    });

    it.each([
      ["Word", "docx"],
      ["PDF", "pdf"],
      ["HTML", "html"],
    ] as const)("saves the task as %s", async (name, format) => {
      render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
      fireEvent.click(await screen.findByRole("button", { name: `Export ${name}` }));

      await waitFor(() =>
        expect(saved).toEqual([{ name: `Plan.${format}`, type: "application/pdf" }]),
      );
      expect(backend.exportSessionDocument).toHaveBeenLastCalledWith("s1", format);
    });

    it("still saves Markdown and JSON", async () => {
      render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
      fireEvent.click(await screen.findByRole("button", { name: "Export Markdown" }));
      await waitFor(() => expect(saved).toHaveLength(1));
      fireEvent.click(screen.getByRole("button", { name: "Export JSON" }));
      await waitFor(() => expect(saved).toHaveLength(2));
      expect(saved.map((file) => file.name)).toEqual(["Plan.md", "Plan.json"]);
    });

    it("waits for a file being made, and says why one could not be", async () => {
      let refuse: (cause: Error) => void = () => undefined;
      vi.mocked(backend.exportSessionDocument).mockReturnValueOnce(
        new Promise((_resolve, reject) => (refuse = reject)),
      );
      render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
      fireEvent.click(await screen.findByRole("button", { name: "Export PDF" }));
      expect(screen.getByRole("button", { name: "Exporting…" })).toBeInTheDocument();
      fireEvent.click(screen.getByRole("button", { name: "Export Word" }));
      expect(backend.exportSessionDocument).toHaveBeenCalledTimes(1);

      await act(async () => refuse(new Error("Export it as Markdown instead.")));

      expect(screen.getByRole("alert")).toHaveTextContent("Export it as Markdown instead.");
      expect(screen.getByRole("button", { name: "Export PDF" })).toBeInTheDocument();
      expect(saved).toEqual([]);
    });
  });

  it("calls the task a task", async () => {
    render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
    expect(await screen.findByRole("button", { name: "Close task settings" })).toBeInTheDocument();
  });
});
