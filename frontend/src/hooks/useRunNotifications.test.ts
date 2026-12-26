import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunRecord } from "../api/types";

type Listener = (run: RunRecord, previous: string | null) => void;
const mocks = vi.hoisted(() => ({
  listeners: new Set<unknown>(),
  session: vi.fn(),
}));

vi.mock("../api/client", () => ({ backend: { session: mocks.session } }));
vi.mock("../store/runs", async (original) => ({
  ...(await original<typeof import("../store/runs")>()),
  useRunPolling: () => undefined,
  onRunTransition: (listener: unknown) => {
    mocks.listeners.add(listener);
    return () => mocks.listeners.delete(listener);
  },
}));

import { useSession } from "../store/session";
import { useToasts } from "../store/toasts";
import { LONG_RUN_MS, runEndedMessage, useRunNotifications } from "./useRunNotifications";

const MINUTES = 60;

describe("run notifications", () => {
  const notify = vi.fn(async () => true);
  const onOpen = vi.fn();
  let focused = false;
  let clicked: (route: string) => void = () => undefined;

  beforeEach(() => {
    vi.clearAllMocks();
    mocks.listeners.clear();
    mocks.session.mockResolvedValue({ id: "s1", title: "Tidy Downloads", mode: "work" });
    focused = false;
    vi.spyOn(document, "hasFocus").mockImplementation(() => focused);
    Object.defineProperty(window, "flowDesktop", {
      value: {
        notify,
        onOpenRoute: (callback: (route: string) => void) => {
          clicked = callback;
          return () => undefined;
        },
      },
      configurable: true,
      writable: true,
    });
    useSession.setState({ sessionId: null });
    useToasts.setState({ toasts: [] });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    Reflect.deleteProperty(window, "flowDesktop");
  });

  function mount(enabled = true) {
    return renderHook(() => useRunNotifications(enabled, onOpen));
  }

  /** What the poller reports when a run changes state. */
  async function change(
    status: RunRecord["status"],
    {
      id = "r1",
      seconds = 0,
      was = "executing" as string | null,
      mode = null as string | null,
    } = {},
  ) {
    const run = {
      id,
      session_id: "s1",
      status,
      started_at: 1_000,
      completed_at: 1_000 + seconds,
      outcome: null,
      error_code: null,
      snapshot: mode ? { mode } : null,
    } as RunRecord;
    await act(async () => {
      for (const listener of mocks.listeners) (listener as Listener)(run, was);
      await Promise.resolve();
      await Promise.resolve();
    });
  }

  const toastTitles = () => useToasts.getState().toasts.map((item) => item.title);

  it("says a task needs you, at once and by name, while Flow is in the background", async () => {
    mount();
    await change("awaiting_approval");
    expect(notify).toHaveBeenCalledExactlyOnceWith(
      "Flow needs you: Tidy Downloads",
      "It is waiting for your answer before it goes on.",
      { route: "/work/s1", attention: true },
    );
    expect(toastTitles()).toEqual([]);
  });

  it("says it even for the task that is open, since nobody is looking at it", async () => {
    useSession.setState({ sessionId: "s1" });
    mount();
    await change("awaiting_approval");
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("tells you a long run ended, and leaves short ones and stops alone", async () => {
    mount();
    await change("completed", { seconds: 59 });
    await change("cancelled", { seconds: 10 * MINUTES });
    expect(notify).not.toHaveBeenCalled();
    await change("completed", { seconds: 2 * MINUTES });
    expect(notify).toHaveBeenCalledExactlyOnceWith(
      "Task done",
      "“Tidy Downloads” took 2 minutes. Open Flow to see the result.",
      { route: "/work/s1", attention: false },
    );
    await change("failed", { seconds: 2 * MINUTES });
    expect(notify).toHaveBeenLastCalledWith(
      "The task stopped with an error",
      expect.stringContaining("Tidy Downloads"),
      expect.anything(),
    );
  });

  it("calls a run what it was, whatever its task is set to since", async () => {
    mount();
    await change("completed", { seconds: 2 * MINUTES, mode: "research" });
    expect(notify).toHaveBeenLastCalledWith(
      "Research finished",
      expect.anything(),
      expect.anything(),
    );
    mocks.session.mockResolvedValue({ id: "s1", title: "Tidy Downloads", mode: "research" });
    await change("completed", { id: "r2", seconds: 2 * MINUTES, mode: "chat" });
    expect(notify).toHaveBeenLastCalledWith("Task done", expect.anything(), expect.anything());
  });

  it("sends no system notification when they are turned off", async () => {
    mount(false);
    await change("awaiting_approval");
    await change("completed", { seconds: 5 * MINUTES });
    expect(notify).not.toHaveBeenCalled();
  });

  it("offers another task's news in the app while you are in it, once each", async () => {
    focused = true;
    useSession.setState({ sessionId: "another" });
    mount(false);
    await change("awaiting_approval");
    expect(toastTitles()).toEqual(["“Tidy Downloads” needs you"]);
    expect(notify).not.toHaveBeenCalled();
    act(() => useToasts.getState().toasts[0].action?.run());
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("/work/s1");

    // Answered: the request is taken back, and its end is news of its own.
    await change("executing", { was: "awaiting_approval" });
    expect(toastTitles()).toEqual([]);
    await change("completed", { seconds: 5 });
    expect(toastTitles()).toEqual(["“Tidy Downloads” is done"]);
  });

  it("says nothing about the task on screen in front of you", async () => {
    focused = true;
    useSession.setState({ sessionId: "s1" });
    mount();
    await change("awaiting_approval");
    await change("completed", { seconds: 5 * MINUTES });
    expect(toastTitles()).toEqual([]);
    expect(notify).not.toHaveBeenCalled();
  });

  it("says nothing about a deleted task, and still tells you when its name cannot be read", async () => {
    mount();
    mocks.session.mockRejectedValueOnce(Object.assign(new Error("gone"), { status: 404 }));
    await change("awaiting_approval");
    expect(notify).not.toHaveBeenCalled();
    mocks.session.mockRejectedValueOnce(new Error("offline"));
    await change("awaiting_approval");
    expect(notify).toHaveBeenCalledTimes(1);
  });

  it("opens the task whose notification was clicked", () => {
    mount();
    act(() => clicked("/coding/s9"));
    expect(onOpen).toHaveBeenCalledExactlyOnceWith("/coding/s9");
  });

  it("words each ending for what happened", () => {
    expect(runEndedMessage("research", "finished", LONG_RUN_MS, "Heat pumps")).toEqual({
      title: "Research finished",
      body: "“Heat pumps” took 1 minute. Open Flow to read it.",
    });
    expect(runEndedMessage("coding", "finished", 90_000, "x").title).toBe("Code session finished");
    expect(runEndedMessage("coding", "failed", 90_000, "x").title).toBe(
      "The code session stopped with an error",
    );
    // 2.x tasks are stored under "chat"; they are Work's.
    expect(runEndedMessage("chat", "finished", 90_000, "x").title).toBe("Task done");
  });
});
