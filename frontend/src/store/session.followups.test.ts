import { beforeEach, describe, expect, it, vi } from "vitest";
import { useFollowups } from "./followups";
import { reduce, useSession } from "./session";

vi.mock("../api/client", () => ({
  backend: {
    sessions: vi.fn(async () => []),
    createSession: vi.fn(async () => ({ id: "new-session" })),
    artifacts: vi.fn(async () => []),
  },
}));

describe("steering and follow-ups (3.0, ADR-062)", () => {
  beforeEach(() => {
    localStorage.clear();
    useFollowups.setState({ queues: {}, paused: {} });
  });

  it("shows a steered message only once the server confirms it", () => {
    const state = {
      ...useSession.getState(),
      busy: true,
      pendingSteers: ["use metric units"],
      timeline: [{ kind: "user" as const, id: "u1", text: "convert this" }],
    };

    const next = reduce(state, { type: "steer_accepted", text: "use metric units" });

    expect(next.pendingSteers).toEqual([]);
    expect(next.timeline?.at(-1)).toMatchObject({ kind: "user", text: "use metric units" });
  });

  it("shows a steered message replayed after a reconnect, with nothing pending", () => {
    const state = {
      ...useSession.getState(),
      busy: true,
      pendingSteers: [],
      timeline: [{ kind: "user" as const, id: "u1", text: "convert this" }],
    };

    const next = reduce(state, { type: "steer_accepted", text: "use metric units" });

    const said = next.timeline?.flatMap((item) => (item.kind === "user" ? [item.text] : []));
    expect(said).toEqual(["convert this", "use metric units"]);
  });

  it("treats a steer that started its own run as that run's prompt", () => {
    const state = {
      ...useSession.getState(),
      busy: false,
      pendingSteers: ["and in French"],
      timeline: [],
    };

    const next = reduce(state, { type: "prompt_started", text: "and in French" });

    expect(next.pendingSteers).toEqual([]);
    expect(next.busy).toBe(true);
    expect(next.timeline).toHaveLength(1);
  });

  it.each([
    [{ stopped: false, status: "completed" as const }, "completed"],
    [{ stopped: true, status: "cancelled" as const }, "stopped"],
    [{ stopped: false, status: "failed" as const }, "failed"],
  ])("remembers how the run ended (%o)", (end, outcome) => {
    const state = { ...useSession.getState(), busy: true, timeline: [] };

    const next = reduce(state, { type: "turn_end", ...end });

    expect(next.lastTurnOutcome).toBe(outcome);
  });

  it("sends the next queued message as its own prompt", async () => {
    const sendPrompt = vi.fn(async () => true);
    useSession.setState({ sessionId: "s1", busy: false, submitting: false, sendPrompt });
    useFollowups.getState().enqueue("s1", "then email it");
    useFollowups.getState().setPaused("s1", true);

    expect(await useSession.getState().sendNextQueued()).toBe(true);

    expect(sendPrompt).toHaveBeenCalledWith("then email it");
    expect(useFollowups.getState().hydrate("s1")).toEqual([]);
    expect(useFollowups.getState().paused.s1).toBe(false);
  });

  it("keeps a queued message, paused, when it could not be sent", async () => {
    const sendPrompt = vi.fn(async () => false);
    useSession.setState({ sessionId: "s1", busy: false, submitting: false, sendPrompt });
    useFollowups.getState().enqueue("s1", "then email it");

    expect(await useSession.getState().sendNextQueued()).toBe(false);

    expect(
      useFollowups
        .getState()
        .hydrate("s1")
        .map((item) => item.text),
    ).toEqual(["then email it"]);
    expect(useFollowups.getState().paused.s1).toBe(true);
  });

  it("sends nothing while a run is still going", async () => {
    const sendPrompt = vi.fn(async () => true);
    useSession.setState({ sessionId: "s1", busy: true, sendPrompt });
    useFollowups.getState().enqueue("s1", "later");

    expect(await useSession.getState().sendNextQueued()).toBe(false);
    expect(sendPrompt).not.toHaveBeenCalled();
  });
});
