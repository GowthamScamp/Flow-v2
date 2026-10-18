import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useResearchRun } from "../store/researchRun";
import { useSession } from "../store/session";
import { LONG_RUN_MS, runEndedMessage, useRunNotifications } from "./useRunNotifications";

describe("run notifications", () => {
  const notify = vi.fn(async () => true);
  let focused = false;

  beforeEach(() => {
    vi.useFakeTimers();
    notify.mockClear();
    focused = false;
    vi.spyOn(document, "hasFocus").mockImplementation(() => focused);
    Object.defineProperty(window, "flowDesktop", {
      value: { notify },
      configurable: true,
      writable: true,
    });
    useSession.setState({ busy: false, mode: "coding", agentState: "idle", timeline: [] });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    Reflect.deleteProperty(window, "flowDesktop");
  });

  function run(elapsedMs: number) {
    act(() => useSession.setState({ busy: true }));
    vi.advanceTimersByTime(elapsedMs);
    act(() => useSession.setState({ busy: false, agentState: "idle" }));
  }

  it("tells you a long run finished while Flow was in the background", () => {
    renderHook(() => useRunNotifications(true));
    run(LONG_RUN_MS + 30_000);
    expect(notify).toHaveBeenCalledWith(
      "Coding run finished",
      "It took 2 minutes. Open Flow to review the changes.",
    );
  });

  it("stays quiet for a short run, while you are watching, or when turned off", () => {
    const { unmount } = renderHook(() => useRunNotifications(true));
    run(10_000);
    focused = true;
    run(LONG_RUN_MS * 2);
    expect(notify).not.toHaveBeenCalled();
    unmount();

    focused = false;
    renderHook(() => useRunNotifications(false));
    run(LONG_RUN_MS * 2);
    expect(notify).not.toHaveBeenCalled();
  });

  it("calls you back when a research plan waits for review", () => {
    renderHook(() => useRunNotifications(true));
    act(() =>
      useResearchRun.setState((state) => ({
        run: {
          ...state.run,
          plan: {
            brief: "b",
            subQuestions: [],
            awaiting: true,
            sourceUrls: [],
            style: "detailed",
            rules: "",
          },
        },
      })),
    );
    expect(notify).toHaveBeenCalledWith(
      "Research plan ready",
      "Review the plan and start the research when you are ready.",
    );
  });

  it("words each ending for what happened, and skips a stop you made", () => {
    expect(runEndedMessage("research", "finished", 90_000, true)?.title).toBe(
      "Research report ready",
    );
    expect(runEndedMessage("chat", "failed", 61_000, false)?.title).toBe(
      "The reply stopped with an error",
    );
    expect(runEndedMessage("coding", "stopped", 600_000, false)).toBeNull();
  });
});
