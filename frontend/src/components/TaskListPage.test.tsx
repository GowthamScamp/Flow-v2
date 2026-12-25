/**
 * All tasks is where a user finds an older task and tidies up. These checks
 * came over from the mode home, which held this list before ADR-074; each one
 * pins a bug that page once had: a list capped at 12, a bulk bar counting rows
 * the search had hidden, a Clear that selected everything, a partial failure
 * reported as success.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { SessionSummary } from "../api/types";
import { backend } from "../api/client";
import { ConfirmProvider } from "./ConfirmDialog";
import { clickWithMouse, press } from "../test/press";
import { useTaskLists } from "../store/taskLists";
import { TaskListPage } from "./TaskListPage";

// `vi.hoisted` so the mock factory, which is lifted above every import, can still
// close over the same spy the assertions read.
const { refresh, kept } = vi.hoisted(() => ({
  refresh: vi.fn(async () => undefined),
  kept: { bootstrap: null as unknown },
}));

vi.mock("../store/app", () => {
  const state = {
    refresh,
    get bootstrap() {
      return kept.bootstrap;
    },
  };
  return {
    useApp: Object.assign((selector: (value: typeof state) => unknown) => selector(state), {
      getState: () => state,
      subscribe: () => () => undefined,
    }),
  };
});

vi.mock("../api/client", () => ({
  backend: {
    allSessions: vi.fn(),
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => ({})),
    restoreSession: vi.fn(async () => ({})),
  },
}));

const now = Math.floor(Date.now() / 1000);

const rows = [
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
] as unknown as SessionSummary[];

const onOpenSession = vi.fn();
const onDeleted = vi.fn();

const onOpenSettings = vi.fn();

async function renderPage(mode: "work" | "coding" = "coding") {
  const view = render(
    <ConfirmProvider>
      <TaskListPage
        mode={mode}
        onOpenSession={onOpenSession}
        onNewConversation={vi.fn()}
        onClose={vi.fn()}
        onDeleted={onDeleted}
        onOpenSettings={onOpenSettings}
      />
    </ConfirmProvider>,
  );
  await waitFor(() => expect(screen.queryByRole("status", { name: /^Loading/ })).toBeNull());
  return view;
}

/** How often the list has been reloaded since the page finished mounting. */
function reloadsSinceMount(before: number): number {
  return refresh.mock.calls.length - before;
}

beforeEach(() => {
  vi.clearAllMocks();
  useTaskLists.setState({ lastDeleteAt: null });
  vi.mocked(backend.deleteSession).mockImplementation(async () => ({}) as never);
  kept.bootstrap = null;
  vi.mocked(backend.allSessions).mockResolvedValue(rows);
});

describe("TaskListPage", () => {
  it("lists only this mode's items, under that mode's name", async () => {
    await renderPage();

    expect(screen.getByRole("heading", { name: "All sessions" })).toBeInTheDocument();
    expect(screen.getByText("Refactor the parser")).toBeInTheDocument();
    expect(screen.queryByText("Not this one")).not.toBeInTheDocument();
  });

  it("counts a 2.x research conversation as one of Work's tasks", async () => {
    await renderPage("work");

    expect(screen.getByRole("heading", { name: "All tasks" })).toBeInTheDocument();
    expect(screen.getByText("Not this one")).toBeInTheDocument();
    // Said on the row's second line, so its title lines up with the others.
    expect(screen.getByText(/^Research ·/)).toBeInTheDocument();
    expect(screen.queryByText("Refactor the parser")).not.toBeInTheDocument();
  });

  it("opens an item", async () => {
    await renderPage();

    fireEvent.click(screen.getByText("Refactor the parser"));

    expect(onOpenSession).toHaveBeenCalledWith("s1");
  });

  it("finds an item by its title", async () => {
    await renderPage();

    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "parser" },
    });

    expect(screen.getByText("Refactor the parser")).toBeInTheDocument();
    expect(screen.queryByText("Older conversation 0")).not.toBeInTheDocument();
  });

  it("says so when the search matches nothing", async () => {
    await renderPage();

    fireEvent.change(screen.getByLabelText("Search sessions"), {
      target: { value: "nothing like this" },
    });

    expect(screen.getByText("No matching sessions")).toBeInTheDocument();
  });

  it("renames an item in place", async () => {
    await renderPage();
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

  it("lists every item, not just the first handful", async () => {
    // The list was capped at 12 with no way to scroll, so anything older than
    // the twelfth was simply unreachable.
    await renderPage();

    expect(screen.getByText("Older conversation 14")).toBeInTheDocument();
    // One per row; the header's "Select all" is deliberately excluded.
    expect(screen.getAllByRole("checkbox", { name: /^Select (?!all sessions)/ })).toHaveLength(16);
  });

  it("deletes a selection in one confirmed action, and says it can be undone", async () => {
    await renderPage();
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
    await renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(backend.deleteSession).not.toHaveBeenCalled());
    // The selection survives, so a mis-click does not cost the user their work.
    expect(screen.getByText("1 selected")).toBeInTheDocument();
  });

  it("selects and clears every row from the header", async () => {
    await renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all sessions" }));
    expect(screen.getByText("16 selected")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
  });

  it("reports a partial failure instead of claiming success", async () => {
    vi.mocked(backend.deleteSession).mockRejectedValueOnce(new Error("locked"));
    await renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete 2" }));

    expect(
      await screen.findByText("1 of 2 could not be deleted. The rest were removed."),
    ).toBeInTheDocument();
  });

  it("deletes one item undoably and reloads the list", async () => {
    await renderPage();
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
  it("does not count items the search has hidden", async () => {
    await renderPage();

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

  it("clears a partial selection instead of extending it", async () => {
    // Clear sits beside the count, so it must always mean "none of these":
    // routing it through the select-all toggle once selected all 16 whenever
    // the selection was partial.
    await renderPage();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));

    expect(screen.queryByText(/\d+ selected/)).not.toBeInTheDocument();
  });

  it("selects the searched list without dropping the rest of the selection", async () => {
    await renderPage();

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

  /**
   * The page read the start-up snapshot, which holds the newest 50: older
   * tasks were neither listed nor deletable, and nothing said so.
   */
  describe("a long history", () => {
    const many = Array.from({ length: 230 }, (_, index) => ({
      id: `old-${index}`,
      mode: "coding",
      title: `Session number ${index}`,
      message_count: 1,
      updated_at: now - index,
      requires_rebind: false,
    })) as unknown as SessionSummary[];

    it("asks for all of it, draws a page, and Select all covers the rest too", async () => {
      vi.mocked(backend.allSessions).mockResolvedValue(many);
      const { container } = await renderPage();

      expect(backend.allSessions).toHaveBeenCalledWith("coding");
      expect(container.querySelectorAll(".session-entry")).toHaveLength(200);
      fireEvent.click(screen.getByLabelText("Select all sessions"));
      expect(screen.getByText("230 selected")).toBeInTheDocument();

      fireEvent.click(screen.getByText("Show 30 more of 30"));
      expect(container.querySelectorAll(".session-entry")).toHaveLength(230);
    }, 15_000);

    it("finds one that is past the first page", async () => {
      vi.mocked(backend.allSessions).mockResolvedValue(many);
      const { container } = await renderPage();

      fireEvent.change(screen.getByLabelText("Search sessions"), {
        target: { value: "number 229" },
      });

      expect(screen.getByText("Session number 229")).toBeInTheDocument();
      expect(container.querySelectorAll(".session-entry")).toHaveLength(1);
    }, 15_000);
  });

  it("says how long unused tasks are kept, from the setting, with the way to it", async () => {
    kept.bootstrap = { settings: { privacy: { history_retention_days: 45 } } };
    await renderPage("work");

    expect(
      screen.getByText(/Tasks not used for 45 days are deleted, unless you pin them\./),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change this" }));
    expect(onOpenSettings).toHaveBeenCalledWith("privacy");
  });

  it("promises nothing while the setting is not known", async () => {
    await renderPage("work");

    expect(screen.queryByText(/not used for/)).not.toBeInTheDocument();
  });

  describe("keeps the keyboard's place", () => {
    /** Three rows on a server that really deletes, and says which are left. */
    async function threeRows() {
      let left = rows.filter((row) => row.mode === "coding").slice(0, 3);
      vi.mocked(backend.allSessions).mockImplementation(async () => left);
      vi.mocked(backend.deleteSession).mockImplementation(async (id) => {
        left = left.filter((row) => row.id !== id);
        return {} as never;
      });
      await renderPage();
      return () => left.map((row) => row.id);
    }

    it("on the next row, where no key deletes it too", async () => {
      const left = await threeRows();
      screen.getByRole("button", { name: "Delete Refactor the parser" }).focus();
      await press("Enter", { repeats: 10 });

      expect(screen.getByRole("group", { name: "Older conversation 0" })).toHaveFocus();
      expect(document.activeElement).not.toHaveAttribute("data-row-action");
      await press(" ");
      await press("Enter", { repeats: 10 });
      expect(left()).toEqual(["bulk-0", "bulk-1"]);
    });

    it("but not after a mouse click", async () => {
      const left = await threeRows();
      clickWithMouse(screen.getByRole("button", { name: "Delete Refactor the parser" }));
      await waitFor(() => expect(screen.queryByText("Refactor the parser")).toBeNull());

      expect(document.body).toHaveFocus();
      await press(" ");
      expect(left()).toEqual(["bulk-0", "bulk-1"]);
    });

    it("on the row's Rename when the field closes", async () => {
      await renderPage();
      fireEvent.click(screen.getByRole("button", { name: "Rename Refactor the parser" }));
      fireEvent.keyDown(screen.getByLabelText("Title"), { key: "Escape" });

      await waitFor(() =>
        expect(screen.getByRole("button", { name: "Rename Refactor the parser" })).toHaveFocus(),
      );
    });

    it("on the selection bar, not its Delete, when the answer is no; on the search when it goes", async () => {
      const left = await threeRows();
      fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
      const remove = screen.getByRole("button", { name: "Delete selected" });
      const bar = remove.closest(".bulk-bar");
      remove.focus();
      await press("Enter");
      screen.getByRole("button", { name: "Cancel" }).focus();
      await press("Enter", { repeats: 10 });
      await waitFor(() => expect(bar).toHaveFocus());
      expect(screen.queryByRole("alertdialog")).toBeNull();

      remove.focus();
      await press("Enter");
      screen.getByRole("button", { name: "Delete" }).focus();
      await press("Enter", { repeats: 10 });
      await waitFor(() => expect(screen.getByLabelText("Search sessions")).toHaveFocus());
      expect(left()).toEqual(["bulk-0", "bulk-1"]);
    });
  });

  it("offers a retry when the history could not be read", async () => {
    vi.mocked(backend.allSessions).mockRejectedValueOnce(new Error("The database is busy."));
    await renderPage();

    expect(screen.getByRole("alert")).toHaveTextContent("The database is busy.");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));

    expect(await screen.findByText("Refactor the parser")).toBeInTheDocument();
  });

  it("says which ones went, for the task open under the page", async () => {
    await renderPage();

    fireEvent.click(screen.getByRole("button", { name: "Delete Refactor the parser" }));

    await waitFor(() => expect(onDeleted).toHaveBeenCalledWith(["s1"]));
  });

  it("opens a task whose model is gone: it can still be read", async () => {
    vi.mocked(backend.allSessions).mockResolvedValue([
      { ...rows[0], requires_rebind: true },
    ] as SessionSummary[]);
    await renderPage();

    fireEvent.click(screen.getByText("Refactor the parser"));

    expect(onOpenSession).toHaveBeenCalledWith("s1");
  });

  it("clears the search, and leaves a rename, on Escape", async () => {
    await renderPage();
    const search = screen.getByLabelText("Search sessions");
    // Nothing to clear: the key is not this field's.
    expect(fireEvent.keyDown(search, { key: "Escape" })).toBe(true);
    fireEvent.change(search, { target: { value: "parser" } });
    expect(fireEvent.keyDown(search, { key: "Escape" })).toBe(false);
    expect(search).toHaveValue("");

    fireEvent.click(screen.getByRole("button", { name: "Rename Refactor the parser" }));
    expect(fireEvent.keyDown(screen.getByLabelText("Title"), { key: "Escape" })).toBe(false);
    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });
});
