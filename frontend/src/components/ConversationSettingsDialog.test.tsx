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

  it("calls the task a task", async () => {
    render(<ConversationSettingsDialog open onOpenChange={vi.fn()} sessionId="s1" />);
    expect(await screen.findByRole("button", { name: "Close task settings" })).toBeInTheDocument();
  });
});
