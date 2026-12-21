/**
 * All tasks is where a user finds an older task and tidies up. These checks
 * came over from the mode home, which held this list before ADR-074; each one
 * pins a bug that page once had: a list capped at 12, a bulk bar counting rows
 * the search had hidden, a Clear that selected everything, a partial failure
 * reported as success.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Bootstrap } from "../api/types";
import { backend } from "../api/client";
import { ConfirmProvider } from "./ConfirmDialog";
import { TaskListPage } from "./TaskListPage";

// `vi.hoisted` so the mock factory, which is lifted above every import, can still
// close over the same spy the assertions read.
const { refresh } = vi.hoisted(() => ({ refresh: vi.fn(async () => undefined) }));

vi.mock("../store/app", () => ({
  useApp: (selector: (state: { refresh: () => Promise<void> }) => unknown) => selector({ refresh }),
}));

vi.mock("../api/client", () => ({
  backend: {
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => ({})),
    restoreSession: vi.fn(async () => ({})),
  },
}));

const now = Math.floor(Date.now() / 1000);

const bootstrap = {
  sessions: [
    {
      id: "s1",
      mode: "coding",
      title: "Refactor the parser",
      message_count: 12,
      updated_at: now,
      requires_rebind: false,
    },
    {
      id: "s2",
      mode: "research",
      title: "Not this one",
      message_count: 3,
      updated_at: now,
      requires_rebind: false,
    },
    // Enough Code sessions to pass the old hard cap of 12.
    ...Array.from({ length: 15 }, (_, index) => ({
      id: `bulk-${index}`,
      mode: "coding",
      title: `Older conversation ${index}`,
      message_count: 0,
      updated_at: now - index * 3600,
      requires_rebind: false,
    })),
  ],
} as unknown as Bootstrap;

const onOpenSession = vi.fn();

function renderPage(mode: "work" | "coding" = "coding") {
  return render(
    <ConfirmProvider>
      <TaskListPage
        bootstrap={bootstrap}
        mode={mode}
        onOpenSession={onOpenSession}
        onNewConversation={vi.fn()}
        onClose={vi.fn()}
      />
    </ConfirmProvider>,
  );
}

/** How often the list has been reloaded since the page finished mounting. */
function reloadsSinceMount(before: number): number {
  return refresh.mock.calls.length - before;
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("TaskListPage", () => {
  it("lists only this mode's items, under that mode's name", () => {
    renderPage();

    expect(screen.getByRole("heading", { name: "All sessions" })).toBeInTheDocument();
    expect(screen.getByText("Refactor the parser")).toBeInTheDocument();
    expect(screen.queryByText("Not this one")).not.toBeInTheDocument();
  });

  it("counts a 2.x research conversation as one of Work's tasks", () => {
    renderPage("work");

    expect(screen.getByRole("heading", { name: "All tasks" })).toBeInTheDocument();
    expect(screen.getByText("Not this one")).toBeInTheDocument();
    // Said on the row's second line, so its title lines up with the others.
    expect(screen.getByText(/^Research ·/)).toBeInTheDocument();
    expect(screen.queryByText("Refactor the parser")).not.toBeInTheDocument();
  });

  it("opens an item", () => {
    renderPage();

    fireEvent.click(screen.getByText("Refactor the parser"));

    expect(onOpenSession).toHaveBeenCalledWith("s1");
  });

  it("finds an item by its title", () => {
    renderPage();

    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "parser" },
    });

    expect(screen.getByText("Refactor the parser")).toBeInTheDocument();
    expect(screen.queryByText("Older conversation 0")).not.toBeInTheDocument();
  });

  it("says so when the search matches nothing", () => {
    renderPage();

    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "nothing like this" },
    });

    expect(screen.getByText("No matching sessions")).toBeInTheDocument();
  });

  it("renames an item in place", async () => {
    renderPage();
    const before = refresh.mock.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "Rename Refactor the parser" }));
    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Rewrite the parser" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", {
        title: "Rewrite the parser",
      }),
    );
    expect(reloadsSinceMount(before)).toBeGreaterThan(0);
  });

  it("lists every item, not just the first handful", () => {
    // The list was capped at 12 with no way to scroll, so anything older than
    // the twelfth was simply unreachable.
    renderPage();

    expect(screen.getByText("Older conversation 14")).toBeInTheDocument();
    // One per row; the header's "Select all" is deliberately excluded.
    expect(screen.getAllByRole("checkbox", { name: /^Select (?!all sessions)/ })).toHaveLength(16);
  });

  it("deletes a selection in one confirmed action, and says it can be undone", async () => {
    renderPage();
    const before = refresh.mock.calls.length;

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    // One question for the batch, naming the count. Every delete here is
    // undoable, so the question must not claim otherwise.
    expect(await screen.findByText("Delete 2 sessions?")).toBeInTheDocument();
    expect(screen.getByText(/You can undo this/)).toBeInTheDocument();
    expect(screen.queryByText(/cannot be undone/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete 2" }));

    await waitFor(() => expect(backend.deleteSession).toHaveBeenCalledTimes(2));
    expect(backend.deleteSession).toHaveBeenCalledWith("s1", { undoable: true });
    expect(backend.deleteSession).toHaveBeenCalledWith("bulk-0", { undoable: true });
    await waitFor(() => expect(reloadsSinceMount(before)).toBeGreaterThan(0));
  });

  it("deletes nothing when the batch question is declined", async () => {
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(backend.deleteSession).not.toHaveBeenCalled());
    // The selection survives, so a mis-click does not cost the user their work.
    expect(screen.getByText("1 selected")).toBeInTheDocument();
  });

  it("selects and clears every row from the header", () => {
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all sessions" }));
    expect(screen.getByText("16 selected")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
  });

  it("reports a partial failure instead of claiming success", async () => {
    vi.mocked(backend.deleteSession).mockRejectedValueOnce(new Error("locked"));
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete 2" }));

    expect(
      await screen.findByText("1 of 2 could not be deleted. The rest were removed."),
    ).toBeInTheDocument();
  });

  it("deletes one item undoably and reloads the list", async () => {
    renderPage();
    const before = refresh.mock.calls.length;

    fireEvent.click(screen.getByRole("button", { name: "Delete Refactor the parser" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("s1", { undoable: true }),
    );
    await waitFor(() => expect(reloadsSinceMount(before)).toBeGreaterThan(0));
  });

  /**
   * Selection and the search box are independent state. Selecting two items
   * and then filtering them away once left the bulk bar advertising
   * "2 selected" over a list containing neither of them, above a Delete button
   * that would remove something else entirely.
   */
  it("does not count items the search has hidden", () => {
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();

    // Matches 1 and 10-14, so both selected rows leave the list.
    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "Older conversation 1" },
    });

    expect(screen.queryByText(/\d+ selected/)).not.toBeInTheDocument();

    // The selection is hidden, not discarded: clearing the search restores it.
    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "" },
    });
    expect(screen.getByText("2 selected")).toBeInTheDocument();
  });

  it("clears a partial selection instead of extending it", () => {
    // Clear sits beside the count, so it must always mean "none of these":
    // routing it through the select-all toggle once selected all 16 whenever
    // the selection was partial.
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));

    expect(screen.queryByText(/\d+ selected/)).not.toBeInTheDocument();
  });

  it("selects the searched list without dropping the rest of the selection", () => {
    renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "Older conversation 1" },
    });

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all sessions" }));
    expect(screen.getByText("6 selected")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "" },
    });
    expect(screen.getByText("7 selected")).toBeInTheDocument();
  });
});
