import { renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RunRecord } from "../api/types";

const runs = vi.hoisted(() => vi.fn<() => Promise<unknown[]>>());
vi.mock("../api/client", () => ({ backend: { runs } }));

function run(id: string, status: RunRecord["status"]): RunRecord {
  return { id, session_id: `s-${id}`, status, started_at: 0 } as RunRecord;
}

/** The poller keeps module state, so every test starts with its own copy. */
async function start() {
  vi.resetModules();
  const store = await import("./runs");
  const seen: string[] = [];
  store.onRunTransition((item, was) => seen.push(`${item.id}: ${was} -> ${item.status}`));
  const view = renderHook(() => store.useRunPolling());
  await vi.advanceTimersByTimeAsync(0);
  return { seen, stop: view.unmount };
}

function hide(hidden: boolean) {
  vi.spyOn(document, "hidden", "get").mockReturnValue(hidden);
  document.dispatchEvent(new Event("visibilitychange"));
}

describe("the shared run poller", () => {
  let stop = () => undefined as void;

  beforeEach(() => {
    vi.useFakeTimers();
    runs.mockReset();
  });

  afterEach(() => {
    stop();
    vi.useRealTimers();
    vi.restoreAllMocks();
    Reflect.deleteProperty(window, "flowDesktop");
  });

  it("says nothing about what was already so when it first looks", async () => {
    runs.mockResolvedValue([run("a", "awaiting_approval"), run("b", "completed")]);
    const poller = await start();
    stop = poller.stop;
    expect(poller.seen).toEqual([]);
  });

  it("reports each change once", async () => {
    runs.mockResolvedValueOnce([run("a", "executing")]);
    runs.mockResolvedValue([run("a", "completed")]);
    const poller = await start();
    stop = poller.stop;
    await vi.advanceTimersByTimeAsync(60_000);
    expect(poller.seen).toEqual(["a: executing -> completed"]);
  });

  it("reports a run first seen waiting on you, but not one first seen finished", async () => {
    // A run can begin and ask between two looks, up to 15 s apart when idle.
    runs.mockResolvedValueOnce([]);
    runs.mockResolvedValue([run("new", "awaiting_approval"), run("restored", "completed")]);
    const poller = await start();
    stop = poller.stop;
    await vi.advanceTimersByTimeAsync(16_000);
    expect(poller.seen).toEqual(["new: null -> awaiting_approval"]);
  });

  it("keeps looking, slowly, while the desktop app is minimised and something runs", async () => {
    Object.defineProperty(window, "flowDesktop", { value: {}, configurable: true });
    runs.mockResolvedValue([run("a", "executing")]);
    const poller = await start();
    stop = poller.stop;
    hide(true);
    const before = runs.mock.calls.length;
    await vi.advanceTimersByTimeAsync(9_000);
    expect(runs).toHaveBeenCalledTimes(before);
    runs.mockResolvedValue([run("a", "awaiting_approval")]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(poller.seen).toEqual(["a: executing -> awaiting_approval"]);
  });

  it("stops while minimised when nothing runs, and in a browser", async () => {
    Object.defineProperty(window, "flowDesktop", { value: {}, configurable: true });
    runs.mockResolvedValue([run("a", "completed")]);
    const idle = await start();
    hide(true);
    let before = runs.mock.calls.length;
    await vi.advanceTimersByTimeAsync(120_000);
    expect(runs).toHaveBeenCalledTimes(before);
    idle.stop();

    Reflect.deleteProperty(window, "flowDesktop");
    hide(false);
    runs.mockResolvedValue([run("a", "executing")]);
    const browser = await start();
    stop = browser.stop;
    hide(true);
    before = runs.mock.calls.length;
    await vi.advanceTimersByTimeAsync(120_000);
    expect(runs).toHaveBeenCalledTimes(before);
  });
});
