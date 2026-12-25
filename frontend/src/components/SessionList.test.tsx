/**
 * The conversation history in the workbench sidebar, and the two operations that
 * can destroy or rewrite a user's data.
 *
 * The delete path had a hole: it removed the row from the server and cleared the
 * session store, but nothing left the route. Deleting the conversation you were
 * reading left the URL pointing at a session the backend no longer had — the
 * transcript stayed on screen, and a reload came back to a dead conversation.
 * `onSessionDeleted` is what the workbench uses to leave.
 */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { backend } from "../api/client";
import { ConfirmProvider } from "./ConfirmDialog";
import type { RunRecord } from "../api/types";
import { useProjects } from "../store/projects";
import { useRuns } from "../store/runs";
import { useTaskLists } from "../store/taskLists";
import { useToasts } from "../store/toasts";
import { clickWithMouse, press } from "../test/press";
import { SessionList } from "./SessionList";

/** Past the time in which a second Delete is the first one pressed twice. */
const aMomentLater = () => useTaskLists.setState({ lastDeleteAt: null });

const resumeSession = vi.fn();
let busy = false;
let openSessionId: string | null = "s1";

vi.mock("../store/session", () => {
  const state = () => ({
    sessionId: openSessionId,
    busy,
    resumeSession: (id: string | null) => resumeSession(id),
    noteTitleOf: () => undefined,
    noteProjectOf: () => undefined,
  });
  return {
    useSession: Object.assign(
      (selector: (value: ReturnType<typeof state>) => unknown) => selector(state()),
      { getState: state },
    ),
  };
});

const rows = [
  {
    id: "s1",
    mode: "coding",
    title: "Open conversation",
    message_count: 9,
    updated_at: Math.floor(Date.now() / 1000),
    requires_rebind: false,
  },
  {
    id: "s2",
    mode: "coding",
    title: "Some other conversation",
    message_count: 2,
    updated_at: Math.floor(Date.now() / 1000),
    requires_rebind: false,
  },
];

vi.mock("../api/client", () => ({
  backend: {
    sessions: vi.fn(async () => rows),
    runs: vi.fn(async () => []),
    updateSession: vi.fn(async () => ({})),
    deleteSession: vi.fn(async () => ({})),
    restoreSession: vi.fn(async () => ({})),
    searchConversations: vi.fn(async () => []),
  },
}));

const onSessionDeleted = vi.fn();

function runRecord(
  sessionId: string,
  status: RunRecord["status"],
  extra: Partial<RunRecord> = {},
): RunRecord {
  return {
    id: `run-${sessionId}`,
    session_id: sessionId,
    turn_id: `turn-${sessionId}`,
    status,
    started_at: Math.floor(Date.now() / 1000),
    completed_at: null,
    outcome: null,
    error_code: null,
    usage: null,
    snapshot: null,
    ...extra,
  };
}

function renderList() {
  return render(
    <ConfirmProvider>
      <SessionList expanded mode="coding" onSessionDeleted={onSessionDeleted} />
    </ConfirmProvider>,
  );
}

beforeEach(() => {
  openSessionId = "s1";
  busy = false;
  onSessionDeleted.mockClear();
  resumeSession.mockClear();
  aMomentLater();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("SessionList", () => {
  it("lists the conversations it loaded", async () => {
    renderList();

    expect(await screen.findByText("Open conversation")).toBeInTheDocument();
    expect(screen.getByText("Some other conversation")).toBeInTheDocument();
  });

  it("renames a conversation and reloads", async () => {
    renderList();
    await screen.findByText("Open conversation");

    fireEvent.click(screen.getByRole("button", { name: "Rename Open conversation" }));
    fireEvent.change(screen.getByLabelText("Title"), {
      target: { value: "Renamed" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Save title" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", { title: "Renamed" }),
    );
  });

  it("leaves a rename on Escape, which must not reach the run on screen", async () => {
    renderList();
    await screen.findByText("Open conversation");
    fireEvent.click(screen.getByRole("button", { name: "Rename Open conversation" }));

    // False when a handler took the key: the workbench stops a run on any other.
    expect(fireEvent.keyDown(screen.getByLabelText("Title"), { key: "Escape" })).toBe(false);

    expect(screen.queryByLabelText("Title")).not.toBeInTheDocument();
  });

  it("deletes at once and offers Undo instead of asking first", async () => {
    renderList();
    await screen.findByText("Open conversation");

    fireEvent.click(screen.getByRole("button", { name: "Delete Open conversation" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("s1", { undoable: true }),
    );
    const undo = useToasts.getState().toasts.at(-1);
    expect(undo?.action?.label).toBe("Undo");
    undo?.action?.run();
    await waitFor(() => expect(backend.restoreSession).toHaveBeenCalledWith("s1"));
  });

  describe("keeps the keyboard's place", () => {
    afterEach(() => {
      vi.mocked(backend.sessions).mockImplementation(async () => rows as never);
      vi.mocked(backend.deleteSession).mockImplementation(async () => ({}) as never);
      vi.mocked(backend.updateSession).mockImplementation(async () => ({}) as never);
    });

    /** Three rows on a server that really deletes, and says how many are left. */
    async function threeRows() {
      let left = [...rows, { ...rows[1], id: "s3", title: "A third conversation" }];
      vi.mocked(backend.sessions).mockImplementation(async () => left as never);
      vi.mocked(backend.deleteSession).mockImplementation(async (id) => {
        left = left.filter((row) => row.id !== id);
        return {} as never;
      });
      renderList();
      await screen.findByText("A third conversation");
      return () => left.map((row) => row.id);
    }

    it("on the next row, where no key deletes it too", async () => {
      // It went to the next row's Delete: a Space, or Enter held a little
      // long, ran down the list and deleted all of it.
      const left = await threeRows();
      screen.getByRole("button", { name: "Delete Open conversation" }).focus();
      await press("Enter");

      expect(screen.getByRole("group", { name: "Some other conversation" })).toHaveFocus();
      expect(document.activeElement).not.toHaveAttribute("data-row-action");
      await press(" ");
      await press("Enter", { repeats: 10 });
      expect(left()).toEqual(["s2", "s3"]);
    });

    it("so that Enter held on Delete deletes one, and the last leaves the list", async () => {
      const left = await threeRows();
      screen.getByRole("button", { name: "Delete A third conversation" }).focus();
      await press("Enter", { repeats: 10 });

      expect(left()).toEqual(["s1", "s2"]);
      // It was the last row, so the one before it.
      expect(screen.getByRole("group", { name: "Some other conversation" })).toHaveFocus();

      for (const title of ["Some other conversation", "Open conversation"]) {
        aMomentLater();
        screen.getByRole("button", { name: `Delete ${title}` }).focus();
        await press("Enter");
      }
      expect(left()).toEqual([]);
      expect(screen.getByRole("group", { name: "sessions" })).toHaveFocus();
    });

    it("but not after a mouse click, whose user is not following the focus", async () => {
      const left = await threeRows();
      clickWithMouse(screen.getByRole("button", { name: "Delete Open conversation" }));
      await waitFor(() => expect(screen.queryByText("Open conversation")).toBeNull());

      expect(document.body).toHaveFocus();
      await press(" ");
      expect(left()).toEqual(["s2", "s3"]);
    });

    it("and a double-click on Delete takes one row, not the one that moves up too", async () => {
      const left = await threeRows();
      clickWithMouse(screen.getByRole("button", { name: "Delete Open conversation" }));
      await waitFor(() => expect(screen.queryByText("Open conversation")).toBeNull());
      // The next row is under the pointer by now.
      clickWithMouse(screen.getByRole("button", { name: "Delete Some other conversation" }));
      await act(async () => undefined);
      expect(left()).toEqual(["s2", "s3"]);

      aMomentLater();
      clickWithMouse(screen.getByRole("button", { name: "Delete Some other conversation" }));
      await waitFor(() => expect(left()).toEqual(["s3"]));
    });

    it("on the next row when a task moves to a project, chosen by a key pressed anew", async () => {
      let left = [...rows];
      vi.mocked(backend.sessions).mockImplementation(async () => left as never);
      vi.mocked(backend.updateSession).mockClear();
      vi.mocked(backend.updateSession).mockImplementation(async (id) => {
        // A server takes a moment: the menu has given the focus back by then.
        await new Promise((answer) => setTimeout(answer, 20));
        left = left.filter((row) => row.id !== id);
        return {} as never;
      });
      useProjects.setState({
        projects: [{ id: "p1", name: "Black holes" } as never],
        revision: 0,
        changed: async () => useProjects.setState({ revision: 1 }),
      });
      render(
        <ConfirmProvider>
          <SessionList expanded mode="coding" query="" excludeProjects heading="Recents" />
        </ConfirmProvider>,
      );
      await screen.findByText("Open conversation");
      screen.getByRole("button", { name: "Move Open conversation to a project" }).focus();

      // The menu opens under the held key, with its first project focused.
      await press("Enter", { repeats: 5 });
      expect(screen.getByRole("button", { name: "Black holes" })).toHaveFocus();
      expect(backend.updateSession).not.toHaveBeenCalled();

      await press("Enter");
      await waitFor(() => expect(screen.queryByText("Open conversation")).toBeNull());
      await waitFor(() =>
        expect(screen.getByRole("group", { name: "Some other conversation" })).toHaveFocus(),
      );
    });

    it("on the row's Rename when the field closes, by Escape, Cancel or Save", async () => {
      renderList();
      await screen.findByText("Open conversation");
      const rename = () => screen.getByRole("button", { name: "Rename Open conversation" });

      fireEvent.click(rename());
      fireEvent.keyDown(screen.getByLabelText("Title"), { key: "Escape" });
      await waitFor(() => expect(rename()).toHaveFocus());

      fireEvent.click(rename());
      const cancel = screen.getByRole("button", { name: "Cancel rename" });
      cancel.focus();
      fireEvent.click(cancel);
      await waitFor(() => expect(rename()).toHaveFocus());

      fireEvent.click(rename());
      fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Renamed" } });
      fireEvent.click(screen.getByRole("button", { name: "Save title" }));
      await waitFor(() => expect(rename()).toHaveFocus());
    });

    it("on the same row when pinning moves it to another group", async () => {
      renderList();
      const pin = await screen.findByRole("button", { name: "Pin Some other conversation" });
      vi.mocked(backend.sessions).mockImplementation(
        async () => [rows[0], { ...rows[1], pinned: true }] as never,
      );
      pin.focus();
      fireEvent.click(pin);

      await waitFor(() =>
        expect(screen.getByRole("button", { name: "Unpin Some other conversation" })).toHaveFocus(),
      );
    });

    it("nowhere else, when it was moved while the delete was under way", async () => {
      let finish: () => void = () => undefined;
      vi.mocked(backend.deleteSession).mockImplementationOnce(
        () => new Promise((resolve) => (finish = () => resolve({} as never))),
      );
      renderList();
      const button = await screen.findByRole("button", { name: "Delete Open conversation" });
      button.focus();
      fireEvent.click(button);
      const search = screen.getByLabelText("Search sessions");
      search.focus();
      onSessionDeleted.mockClear();
      finish();

      await waitFor(() => expect(onSessionDeleted).toHaveBeenCalledWith("s1"));
      expect(search).toHaveFocus();
    });
  });

  it("reports the deleted conversation so the caller can leave a dead route", async () => {
    renderList();
    await screen.findByText("Open conversation");

    fireEvent.click(screen.getByRole("button", { name: "Delete Open conversation" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("s1", { undoable: true }),
    );
    // The open one: the store is cleared *and* the caller is told which id went.
    expect(resumeSession).toHaveBeenCalledWith(null);
    await waitFor(() => expect(onSessionDeleted).toHaveBeenCalledWith("s1"));
  });

  it("does not clear the open conversation when a different one is deleted", async () => {
    renderList();
    await screen.findByText("Some other conversation");

    fireEvent.click(screen.getByRole("button", { name: "Delete Some other conversation" }));

    await waitFor(() =>
      expect(backend.deleteSession).toHaveBeenCalledWith("s2", { undoable: true }),
    );
    expect(resumeSession).not.toHaveBeenCalled();
    await waitFor(() => expect(onSessionDeleted).toHaveBeenCalledWith("s2"));
  });

  it("opens another task while this one works, and one whose model is gone", async () => {
    // Every row was disabled for as long as a run went on, so a long task
    // locked the user out of all the others.
    busy = true;
    vi.mocked(backend.sessions).mockResolvedValueOnce([
      rows[0],
      { ...rows[1], requires_rebind: true },
    ] as never);
    renderList();

    const other = (await screen.findByText("Some other conversation")).closest("button");
    expect(other).toBeEnabled();
    fireEvent.click(other as HTMLElement);

    expect(resumeSession).toHaveBeenCalledWith("s2");
  });

  it("renders a long history one page at a time", async () => {
    // Thousands of rows mounted at once made the sidebar the slowest part of
    // startup for a long-lived install (Phase 8.1).
    const now = Math.floor(Date.now() / 1000);
    const many = Array.from({ length: 130 }, (_, index) => ({
      id: `bulk-${index}`,
      mode: "coding",
      title: `Bulk conversation ${index}`,
      message_count: 1,
      updated_at: now - index,
      requires_rebind: false,
    }));
    vi.mocked(backend.sessions).mockResolvedValue(many as never);
    try {
      // Counted by selector: a query by role works out the name of every one of
      // the 500-odd buttons, which is all the time this test ever took.
      const { container } = renderList();
      await screen.findByText("Bulk conversation 0");
      expect(container.querySelectorAll(".session-row")).toHaveLength(100);

      fireEvent.click(screen.getByText("Show 30 more of 30"));

      expect(container.querySelectorAll(".session-row")).toHaveLength(130);
      expect(container.querySelector(".session-more")).toBeNull();
    } finally {
      vi.mocked(backend.sessions).mockImplementation(async () => rows as never);
    }
  });

  it("says when a task needs you, and puts it at the top of Today", async () => {
    vi.mocked(backend.runs).mockResolvedValue([
      runRecord("s2", "awaiting_approval"),
      runRecord("s1", "completed"),
    ] as never);
    try {
      const { container } = renderList();

      expect(await screen.findByText("Needs you")).toBeInTheDocument();
      // s1 came first from the server; the task waiting on you now leads.
      const titles = [...container.querySelectorAll(".session-open strong span")].map(
        (node) => node.textContent,
      );
      expect(titles).toEqual(["Some other conversation", "Open conversation"]);
      // A finished task says nothing: "Done" on every row is noise.
      expect(screen.queryByText("Done")).not.toBeInTheDocument();
    } finally {
      vi.mocked(backend.runs).mockResolvedValue([] as never);
      useRuns.setState({ runs: [] });
    }
  });

  it("says how a task's latest run ended when it did not finish", async () => {
    vi.mocked(backend.runs).mockResolvedValue([
      runRecord("s1", "failed"),
      runRecord("s2", "failed", { outcome: "interrupted", error_code: "backend_restarted" }),
    ] as never);
    try {
      renderList();

      expect(await screen.findByText("Failed")).toBeInTheDocument();
      // A restart cut it short: not the task's fault, so not "Failed".
      expect(screen.getByText("Interrupted")).toBeInTheDocument();
    } finally {
      vi.mocked(backend.runs).mockResolvedValue([] as never);
      useRuns.setState({ runs: [] });
    }
  });

  it("leaves conversations that live in a project out of Recents", async () => {
    render(
      <ConfirmProvider>
        <SessionList expanded mode="coding" query="" excludeProjects heading="Recents" />
      </ConfirmProvider>,
    );

    await screen.findByText("Open conversation");
    expect(backend.sessions).toHaveBeenLastCalledWith({ inProject: false });
    expect(screen.getByRole("heading", { name: "Recents" })).toBeInTheDocument();
    // The sidebar owns the search field.
    expect(screen.queryByLabelText("Search sessions")).toBeNull();
  });

  it("moves a conversation into a project from its row", async () => {
    useProjects.setState({
      projects: [
        {
          id: "p1",
          name: "Black holes",
          instructions: "",
          created_at: 1,
          updated_at: 2,
          session_count: 0,
          origin_mode: "research",
        },
      ],
      revision: 0,
      changed: vi.fn(async () => undefined),
    });
    renderList();
    await screen.findByText("Open conversation");

    fireEvent.click(screen.getByRole("button", { name: "Move Open conversation to a project" }));
    fireEvent.click(await screen.findByRole("button", { name: "Black holes" }));

    await waitFor(() =>
      expect(backend.updateSession).toHaveBeenCalledWith("s1", { project_id: "p1" }),
    );
  });

  it("says which project a search result is in", async () => {
    useProjects.setState({
      projects: [
        {
          id: "p1",
          name: "Black holes",
          instructions: "",
          created_at: 1,
          updated_at: 2,
          session_count: 1,
          origin_mode: "research",
        },
      ],
    });
    vi.mocked(backend.searchConversations).mockResolvedValueOnce([
      {
        session_id: "s9",
        title: "Event horizons",
        mode: "coding",
        updated_at: 1,
        pinned: false,
        message_seq: null,
        project_id: "p1",
        snippet: [{ text: "horizons", match: true }],
      },
    ]);
    render(
      <ConfirmProvider>
        <SessionList expanded mode="coding" query="horizons" excludeProjects />
      </ConfirmProvider>,
    );

    expect(await screen.findByText("in Black holes")).toBeInTheDocument();
  });
});
