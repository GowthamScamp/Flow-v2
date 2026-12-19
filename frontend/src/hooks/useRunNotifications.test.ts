import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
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
      "Code session finished",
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

  it("words each ending for what happened, and skips a stop you made", () => {
    expect(runEndedMessage("research", "finished", 90_000, true)?.title).toBe(
      "Research report ready",
    );
    expect(runEndedMessage("work", "failed", 61_000, false)?.title).toBe(
      "The task stopped with an error",
    );
    expect(runEndedMessage("work", "finished", 61_000, false)?.title).toBe("Task done");
    expect(runEndedMessage("coding", "stopped", 600_000, false)).toBeNull();
  });
});
