import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionSummary } from "../api/types";
import { useSession } from "../store/session";
import { useTaskLists } from "../store/taskLists";
import { useToasts } from "../store/toasts";
import { ConfirmProvider } from "./ConfirmDialog";
import { SessionList } from "./SessionList";
import { TaskListPage } from "./TaskListPage";

const server = vi.hoisted(() => ({
  rows: [] as { id: string }[],
  deleted: [] as { id: string }[],
}));

vi.mock("../api/client", () => ({
  backend: {
    allSessions: vi.fn(async () => server.rows),
    sessions: vi.fn(async () => server.rows),
    runs: vi.fn(async () => []),
    projects: vi.fn(async () => []),
    bootstrap: vi.fn(async () => ({ settings: { privacy: {} }, sessions: [] })),
    deleteSession: vi.fn(async (id: string) => {
      server.deleted = server.rows.filter((row) => row.id === id);
      server.rows = server.rows.filter((row) => row.id !== id);
    }),
    restoreSession: vi.fn(async () => {
      server.rows = [...server.deleted, ...server.rows];
    }),
  },
  authToken: vi.fn(async () => null),
}));

const task = (id: string) =>
  ({
    id,
    title: `Task ${id}`,
    mode: "work",
    updated_at: Date.now() / 1000,
    created_at: 1,
    message_count: 1,
  }) as unknown as SessionSummary;

/** Recents beside All tasks, as the window has them. */
function show(page: boolean) {
  return (
    <ConfirmProvider>
      <div data-testid="recents">
        <SessionList expanded mode="work" />
      </div>
      {page && (
        <div data-testid="all">
          <TaskListPage
            mode="work"
            onOpenSession={vi.fn()}
            onNewConversation={vi.fn()}
            onClose={vi.fn()}
          />
        </div>
      )}
    </ConfirmProvider>
  );
}

const inList = (list: "recents" | "all", name: string) =>
  within(screen.getByTestId(list)).queryByText(name);

describe("Recents and All tasks", () => {
  beforeEach(() => {
    localStorage.clear();
    useToasts.setState({ toasts: [] });
    useTaskLists.setState({ lastDeleteAt: null });
    useSession.setState({ sessionId: "b", busy: false });
    server.rows = [task("a"), task("b")];
  });

  it.each([
    ["all", "recents"],
    ["recents", "all"],
  ] as const)("both follow a delete in %s, and its Undo", async (from, other) => {
    const view = render(show(true));
    await waitFor(() => expect(inList(other, "Task a")).toBeInTheDocument());
    await waitFor(() => expect(inList(from, "Task a")).toBeInTheDocument());

    fireEvent.click(
      within(screen.getByTestId(from)).getByRole("button", { name: /^Delete.*Task a/ }),
    );
    await waitFor(() => expect(inList(other, "Task a")).toBeNull());
    expect(inList(other, "Task b")).toBeInTheDocument();

    // The page is closed before the Undo is pressed.
    if (from === "all") view.rerender(show(false));
    await waitFor(() => expect(useToasts.getState().toasts).toHaveLength(1));
    act(() => useToasts.getState().toasts[0].action?.run());
    await waitFor(() => expect(inList(other, "Task a")).toBeInTheDocument());
  });
});
