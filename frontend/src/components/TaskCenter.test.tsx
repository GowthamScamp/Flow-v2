import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { MemoryNavigationProvider, useLocation } from "../app/navigation";
import { backend } from "../api/client";
import type { RunRecord } from "../api/types";
import { useRuns } from "../store/runs";
import { TaskCenter } from "./TaskCenter";

vi.mock("../api/client", () => ({
  backend: { runs: vi.fn(), sessions: vi.fn(), session: vi.fn() },
}));

const idleRun = {
  id: "run-1",
  session_id: "session-1",
  status: "completed",
  started_at: 0,
} as unknown as RunRecord;

const activeRun = { ...idleRun, id: "run-2", status: "executing" } as RunRecord;

function mount() {
  render(
    <MemoryNavigationProvider>
      <TaskCenter sessions={[]} />
    </MemoryNavigationProvider>,
  );
}

/** Run state is one shared store; start each test from an empty poll. */
function resetRuns() {
  useRuns.setState({ runs: [], error: null, loaded: false, revision: 0 });
}

/** Let the in-flight poll settle, then advance the scheduled wait. */
async function advance(ms: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(ms);
  });
}

describe("TaskCenter polling", () => {
  beforeEach(() => {
    resetRuns();
    vi.useFakeTimers();
    vi.mocked(backend.sessions).mockResolvedValue([]);
    vi.mocked(backend.runs).mockReset();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("polls slowly while nothing is running", async () => {
    // An idle desktop app should be idle. This used to fire two requests every
    // 2.5s for the lifetime of the process, whatever was or was not happening.
    vi.mocked(backend.runs).mockResolvedValue([idleRun]);
    mount();
    await advance(0);
    expect(backend.runs).toHaveBeenCalledTimes(1);

    await advance(2_500);
    expect(backend.runs).toHaveBeenCalledTimes(1);

    await advance(13_000);
    expect(backend.runs).toHaveBeenCalledTimes(2);
  });

  it("polls quickly while a run is in flight", async () => {
    vi.mocked(backend.runs).mockResolvedValue([activeRun]);
    mount();
    await advance(0);
    expect(backend.runs).toHaveBeenCalledTimes(1);

    await advance(2_100);
    expect(backend.runs).toHaveBeenCalledTimes(2);
  });

  it("says how many tasks run in the button's name, as its badge shows", async () => {
    vi.mocked(backend.runs).mockResolvedValue([activeRun]);
    mount();
    expect(screen.getByRole("button", { name: "Open Task Center" })).toBeInTheDocument();
    await advance(0);

    expect(screen.getByRole("button", { name: "Open Task Center, 1 active" })).toBeInTheDocument();
  });

  it("stops entirely while the window is hidden", async () => {
    vi.mocked(backend.runs).mockResolvedValue([activeRun]);
    mount();
    await advance(0);
    const before = vi.mocked(backend.runs).mock.calls.length;

    vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    await advance(60_000);

    expect(backend.runs).toHaveBeenCalledTimes(before);
  });

  it("catches up immediately when the window comes back", async () => {
    vi.mocked(backend.runs).mockResolvedValue([activeRun]);
    mount();
    await advance(0);

    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    document.dispatchEvent(new Event("visibilitychange"));
    await advance(60_000);
    const whileHidden = vi.mocked(backend.runs).mock.calls.length;

    hidden.mockReturnValue(false);
    document.dispatchEvent(new Event("visibilitychange"));
    await advance(0);

    // Not after the next interval — what the user sees on return must be fresh.
    expect(backend.runs).toHaveBeenCalledTimes(whileHidden + 1);
  });

  it("does not refetch the session list on every idle tick", async () => {
    // Titles are all it contributes, and the set barely changes. Pairing it
    // with every runs() call doubled the request rate for nothing.
    vi.mocked(backend.runs).mockResolvedValue([]);
    mount();
    await advance(0);
    await advance(16_000);

    expect(backend.runs).toHaveBeenCalledTimes(2);
    expect(backend.sessions).not.toHaveBeenCalled();
  });

  it("reads the titles once per opening, however long the list stays open", async () => {
    // A new list each time, as from the server.
    const task = { id: "session-1", title: "A task", mode: "work" } as never;
    vi.mocked(backend.runs).mockImplementation(async () => [{ ...activeRun }]);
    vi.mocked(backend.sessions).mockClear().mockResolvedValue([task]);
    render(
      <MemoryNavigationProvider>
        <TaskCenter sessions={[task]} />
      </MemoryNavigationProvider>,
    );
    await advance(0);
    fireEvent.click(screen.getByRole("button", { name: "Open Task Center, 1 active" }));
    await advance(10_000);

    expect(backend.sessions).toHaveBeenCalledTimes(1);
  });

  it("looks a run's unknown task up once, not on every poll", async () => {
    // The task may not be in the list at all (it holds the newest 200), and
    // asking again every two seconds would not put it there.
    vi.mocked(backend.runs).mockImplementation(async () => [{ ...activeRun }]);
    vi.mocked(backend.sessions).mockClear();
    mount();
    await advance(0);
    expect(backend.sessions).toHaveBeenCalledTimes(1);

    await advance(10_000);
    expect(vi.mocked(backend.runs).mock.calls.length).toBeGreaterThan(3);
    expect(backend.sessions).toHaveBeenCalledTimes(1);
  });
});

describe("TaskCenter routes a run to its own mode", () => {
  beforeEach(resetRuns);

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  /** Renders the current path so navigation can be asserted on. */
  function Probe() {
    return <b data-testid="path">{useLocation().pathname}</b>;
  }

  async function openTaskAndReadPath(mode: string): Promise<string | null> {
    const session = { id: "session-1", title: "A task", mode } as never;
    vi.mocked(backend.runs).mockResolvedValue([idleRun]);
    vi.mocked(backend.sessions).mockResolvedValue([session]);
    render(
      <MemoryNavigationProvider>
        <Probe />
        <TaskCenter sessions={[session]} />
      </MemoryNavigationProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: "Open Task Center" }));
    fireEvent.click(await screen.findByText("A task"));
    // Out of the way of the task it just opened.
    await waitFor(() => expect(screen.queryByText("Task Center")).not.toBeInTheDocument());
    return screen.getByTestId("path").textContent;
  }

  it.each([
    ["chat", "/work/session-1"],
    ["work", "/work/session-1"],
    ["research", "/work/session-1"],
    ["coding", "/coding/session-1"],
  ])("opens a %s run at %s", async (mode, expected) => {
    // Every non-research mode used to collapse to "coding", so a chat run
    // opened at /coding/<id> and the workbench mounted the coding loop over a
    // transcript that had no workspace and no tools.
    expect(await openTaskAndReadPath(mode)).toBe(expected);
  });

  async function openUnknownTask() {
    vi.mocked(backend.runs).mockResolvedValue([idleRun]);
    vi.mocked(backend.sessions).mockResolvedValue([]);
    render(
      <MemoryNavigationProvider>
        <Probe />
        <TaskCenter sessions={[]} />
      </MemoryNavigationProvider>,
    );
    const before = screen.getByTestId("path").textContent;
    fireEvent.click(screen.getByRole("button", { name: "Open Task Center" }));
    fireEvent.click(await screen.findByRole("button", { name: /^A task/ }));
    return before;
  }

  it("asks which mode a task it cannot name belongs to", async () => {
    vi.mocked(backend.session).mockResolvedValue({ id: "session-1", mode: "work" } as never);
    await openUnknownTask();
    await waitFor(() => expect(screen.getByTestId("path").textContent).toBe("/work/session-1"));
  });

  it("says so when the task has been deleted, and stays where it is", async () => {
    vi.mocked(backend.session).mockRejectedValue(
      Object.assign(new Error("not found"), { status: 404 }),
    );
    const before = await openUnknownTask();
    expect(await screen.findByText(/no longer here/)).toBeInTheDocument();
    expect(screen.getByTestId("path").textContent).toBe(before);
  });
});
