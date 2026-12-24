import { act, fireEvent, render as renderBare, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import type { ArtifactRecord } from "../api/types";
import { openInCanvas } from "../lib/canvas";
import { useApp } from "../store/app";
import { useSession } from "../store/session";
import { reloadDrafts } from "../store/unsavedDrafts";
import CanvasPanel from "./CanvasPanel";
import { ConfirmProvider } from "./ConfirmDialog";

vi.mock("./CodeEditor", () => ({
  CodeEditor: ({ value, onChange }: { value: string; onChange: (value: string) => void }) => (
    <textarea aria-label="Canvas text" value={value} onChange={(e) => onChange(e.target.value)} />
  ),
}));

const render = (ui: Parameters<typeof renderBare>[0]) =>
  renderBare(ui, { wrapper: ConfirmProvider });

function canvas(id: string, createdAt: number, extra: Partial<ArtifactRecord> = {}) {
  return {
    id,
    session_id: "s1",
    run_id: null,
    kind: "canvas",
    title: `Canvas ${id}`,
    content: `text of ${id}`,
    metadata: { language: "markdown" },
    created_at: createdAt,
    updated_at: createdAt,
    ...extra,
  } as ArtifactRecord;
}

const text = () => screen.getByLabelText("Canvas text");

describe("CanvasPanel", () => {
  beforeEach(() => {
    localStorage.clear();
    reloadDrafts();
    useApp.setState({ canvasId: null });
    useSession.setState({ sessionId: "s1", artifacts: [] });
  });

  // The server lists the newest first and this showed the last, so reopening a
  // task brought up its first canvas rather than the one just worked on.
  it("shows the newest canvas when none is chosen", () => {
    useSession.setState({ artifacts: [canvas("new", 20), canvas("old", 10)] });
    render(<CanvasPanel />);
    expect(text()).toHaveValue("text of new");
  });

  it("puts a canvas opened from the chat first, as the server lists them", async () => {
    vi.spyOn(backend, "createCanvas").mockResolvedValue(canvas("made", 30));
    useSession.setState({ artifacts: [canvas("old", 10)] });
    await openInCanvas({ title: "Made", content: "x", language: "text" });
    expect(useSession.getState().artifacts.map((item) => item.id)).toEqual(["made", "old"]);
    expect(useApp.getState().canvasId).toBe("made");
  });

  it("keeps an unsaved edit when its tab closes, and clears it once saved", async () => {
    useSession.setState({ artifacts: [canvas("a", 10)] });
    const update = vi
      .spyOn(backend, "updateCanvas")
      .mockResolvedValue(canvas("a", 10, { content: "edited", updated_at: 11 }));
    const first = render(<CanvasPanel />);
    fireEvent.change(text(), { target: { value: "edited" } });
    first.unmount();

    const second = render(<CanvasPanel />);
    expect(text()).toHaveValue("edited");
    fireEvent.click(screen.getByRole("button", { name: "Save canvas" }));
    await waitFor(() => expect(update).toHaveBeenCalledWith("a", { content: "edited" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Save canvas" })).toBeDisabled());
    second.unmount();

    // The agent's later version shows, not the old draft.
    useSession.setState({ artifacts: [canvas("a", 10, { content: "newer" })] });
    render(<CanvasPanel />);
    expect(text()).toHaveValue("newer");
  });

  it("does not lose what was typed while a save was under way", async () => {
    useSession.setState({ artifacts: [canvas("a", 10)] });
    let finish!: (record: ArtifactRecord) => void;
    vi.spyOn(backend, "updateCanvas").mockReturnValue(new Promise((done) => (finish = done)));
    render(<CanvasPanel />);
    fireEvent.change(text(), { target: { value: "one" } });
    fireEvent.click(screen.getByRole("button", { name: "Save canvas" }));
    fireEvent.change(text(), { target: { value: "one two" } });
    await act(async () => finish(canvas("a", 10, { content: "one", updated_at: 11 })));
    expect(text()).toHaveValue("one two");
    expect(screen.getByRole("button", { name: "Save canvas" })).toBeEnabled();
  });

  it("asks before an earlier version replaces unsaved changes", async () => {
    useSession.setState({
      artifacts: [
        canvas("a", 10, {
          metadata: { language: "markdown", versions: [{ content: "v1", saved_at: 5 }] },
        }),
      ],
    });
    render(<CanvasPanel />);
    expect(screen.getByRole("option", { name: "1 earlier version" })).toBeInTheDocument();
    fireEvent.change(text(), { target: { value: "unsaved" } });
    fireEvent.change(screen.getByLabelText("Compare with a version"), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: "Restore this version" }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));
    fireEvent.click(screen.getByRole("button", { name: "Back to editing" }));
    expect(text()).toHaveValue("unsaved");
  });
});
