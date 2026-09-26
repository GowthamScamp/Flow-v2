/**
 * The mode home is where you land for a workflow, and its "Recent conversations"
 * list was read-only: a conversation could only be renamed or deleted from the
 * workbench sidebar, which you can only reach by first opening a conversation.
 * Managing your own chat history therefore required opening one you did not want.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryNavigationProvider, useLocation } from "../app/navigation";
import type { Bootstrap } from "../api/types";
import { backend } from "../api/client";
import { ConfirmProvider } from "./ConfirmDialog";
import { ModeHome } from "./ModeHome";

// `vi.hoisted` so the mock factory, which is lifted above every import, can still
// close over the same spy the assertions read.
const { refresh } = vi.hoisted(() => ({ refresh: vi.fn(async () => undefined) }));

vi.mock("../store/app", () => ({
  useApp: (selector: (state: { refresh: () => Promise<void> }) => unknown) =>
    selector({ refresh }),
}));

vi.mock("../api/client", () => ({
  backend: {
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => ({})),
  },
}));

const bootstrap = {
  settings: {
    selected_provider_id: "provider",
    research: { selected_search_profile_id: null },
  },
  providers: [
    {
      id: "provider",
      name: "OpenRouter",
      kind: "openrouter",
      model: "openrouter/free",
      enabled: true,
      last_health: "healthy",
      api_key_configured: true,
    },
  ],
  workspaces: [],
  sessions: [
    {
      id: "s1",
      mode: "coding",
      title: "Refactor the parser",
      message_count: 12,
      updated_at: Math.floor(Date.now() / 1000),
      requires_rebind: false,
    },
    {
      id: "s2",
      mode: "research",
      title: "Not this one",
      message_count: 3,
      updated_at: Math.floor(Date.now() / 1000),
      requires_rebind: false,
    },
    // Enough coding sessions to pass the old hard cap of 12.
    ...Array.from({ length: 15 }, (_, index) => ({
      id: `bulk-${index}`,
      mode: "coding",
      title: `Older conversation ${index}`,
      message_count: 0,
      updated_at: Math.floor(Date.now() / 1000) - index * 3600,
      requires_rebind: false,
    })),
  ],
} as unknown as Bootstrap;

function renderHome() {
  return render(
    <MemoryNavigationProvider initialPath="/coding">
      <ConfirmProvider>
        <HomeTestRoute />
      </ConfirmProvider>
    </MemoryNavigationProvider>
  );
}

beforeEach(() => {
  refresh.mockClear();
});

describe("ModeHome", () => {
  it("lists only this mode's conversations", () => {
    renderHome();

    expect(screen.getByText("Refactor the parser")).toBeInTheDocument();
    expect(screen.queryByText("Not this one")).not.toBeInTheDocument();
  });

  it("still opens a conversation", () => {
    renderHome();

    fireEvent.click(screen.getByText("Refactor the parser"));

    expect(screen.getByText("workbench for s1")).toBeInTheDocument();
  });

  it("renames a conversation in place", async () => {
    renderHome();

    fireEvent.click(screen.getByRole("button", { name: "Rename Refactor the parser" }));
    fireEvent.change(screen.getByLabelText("Conversation title"), {
      target: { value: "Rewrite the parser" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", {
        title: "Rewrite the parser",
      })
    );
    expect(refresh).toHaveBeenCalled();
  });

  it("does not send a rename that was cancelled to an empty field", async () => {
    renderHome();

    fireEvent.click(screen.getByRole("button", { name: "Rename Refactor the parser" }));
    fireEvent.change(screen.getByLabelText("Conversation title"), {
      target: { value: "   " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Cancel rename" }));

    expect(backend.updateSession).not.toHaveBeenCalled();
  });

  it("lists every conversation, not just the first handful", () => {
    // The list was capped at 12 with no way to scroll, so anything older than
    // the twelfth was simply unreachable from this screen.
    renderHome();

    expect(screen.getByText("Older conversation 14")).toBeInTheDocument();
    // One per row; the header's "Select all" is deliberately excluded.
    expect(
      screen.getAllByRole("checkbox", { name: /^Select (?!all conversations)/ })
    ).toHaveLength(16);
  });

  it("deletes a selection in one confirmed action", async () => {
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    // One question for the batch, naming the count.
    expect(await screen.findByText("Delete 2 conversations?")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete 2" }));

    await waitFor(() => expect(backend.deleteSession).toHaveBeenCalledTimes(2));
    expect(backend.deleteSession).toHaveBeenCalledWith("s1");
    expect(backend.deleteSession).toHaveBeenCalledWith("bulk-0");
    expect(refresh).toHaveBeenCalled();
  });

  it("deletes nothing when the batch question is declined", async () => {
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(backend.deleteSession).not.toHaveBeenCalled());
    // The selection survives, so a mis-click does not cost the user their work.
    expect(screen.getByText("1 selected")).toBeInTheDocument();
  });

  it("selects and clears every row from the header", () => {
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all conversations" }));
    expect(screen.getByText("16 selected")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(screen.queryByText(/selected/)).not.toBeInTheDocument();
  });

  it("reports a partial failure instead of claiming success", async () => {
    vi.mocked(backend.deleteSession).mockRejectedValueOnce(new Error("locked"));
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    fireEvent.click(screen.getByRole("button", { name: /Delete selected/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Delete 2" }));

    expect(
      await screen.findByText("1 of 2 could not be deleted. The rest were removed.")
    ).toBeInTheDocument();
  });

  it("asks before deleting and reloads the list once confirmed", async () => {
    renderHome();

    fireEvent.click(screen.getByRole("button", { name: "Delete Refactor the parser" }));
    expect(
      await screen.findByText("Delete “Refactor the parser”?")
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(backend.deleteSession).toHaveBeenCalledWith("s1"));
    expect(refresh).toHaveBeenCalled();
  });

  /**
   * Selection and the search box are independent state, and every consumer read
   * `selected` while the list showed `sessions`. Selecting two conversations and
   * then filtering them away left the bulk bar advertising "2 selected" over a
   * list containing neither of them, above a Delete button that would remove
   * something else entirely.
   */
  it("does not count conversations the filter has hidden", () => {
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "Select Older conversation 0" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();

    // Matches 1 and 10-14, so both selected rows leave the list.
    fireEvent.change(screen.getByLabelText("Search recent conversations"), {
      target: { value: "Older conversation 1" },
    });

    expect(screen.queryByText(/\d+ selected/)).not.toBeInTheDocument();

    // The selection is hidden, not discarded: clearing the filter restores it.
    fireEvent.change(screen.getByLabelText("Search recent conversations"), {
      target: { value: "" },
    });
    expect(screen.getByText("2 selected")).toBeInTheDocument();
  });

  it("clears a partial selection instead of extending it", () => {
    // Clear sits beside the count, so it must always mean "none of these" --
    // routing it through the select-all toggle made it select all 16 whenever
    // the selection was partial.
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.click(screen.getByRole("button", { name: "Clear" }));

    expect(screen.queryByText(/\d+ selected/)).not.toBeInTheDocument();
  });

  it("selects the filtered list without dropping the rest of the selection", () => {
    renderHome();

    fireEvent.click(screen.getByRole("checkbox", { name: "Select Refactor the parser" }));
    fireEvent.change(screen.getByLabelText("Search recent conversations"), {
      target: { value: "Older conversation 1" },
    });

    fireEvent.click(screen.getByRole("checkbox", { name: "Select all conversations" }));
    expect(screen.getByText("6 selected")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Search recent conversations"), {
      target: { value: "" },
    });
    expect(screen.getByText("7 selected")).toBeInTheDocument();
  });
});

function HomeTestRoute() {
  const location = useLocation();
  if (location.pathname.startsWith("/coding/")) {
    return <div>workbench for {location.pathname.split("/")[2]}</div>;
  }
  return <ModeHome bootstrap={bootstrap} mode="coding" onOpenSettings={vi.fn()} />;
}
