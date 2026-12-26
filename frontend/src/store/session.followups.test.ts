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

  it("holds a steered message back once the server confirms it, until it is read", () => {
    const state = {
      ...useSession.getState(),
      busy: true,
      pendingSteers: ["use metric units"],
      timeline: [{ kind: "user" as const, id: "u1", text: "convert this" }],
    };

    const taken = {
      ...state,
      ...reduce(state, { type: "steer_accepted", text: "use metric units" }),
    };

    expect(taken.pendingSteers).toEqual([]);
    expect(taken.waitingMessages).toMatchObject([{ text: "use metric units", own: true }]);
    expect(taken.timeline).toHaveLength(1);

    const read = reduce(taken, { type: "steer_read", count: 1 });

    expect(read.waitingMessages).toEqual([]);
    expect(read.timeline?.at(-1)).toMatchObject({
      kind: "user",
      text: "use metric units",
      steered: true,
    });
  });

  // The owner's report: a message sent while an answer was being written cut it in
  // two, and the rest of the answer stood below the message as if it replied to it.
  it("keeps the answer being written in one piece, above the message sent meanwhile", () => {
    let state = {
      ...useSession.getState(),
      busy: true,
      pendingSteers: ["do a latest research search"],
      timeline: [{ kind: "user" as const, id: "u1", text: "Explain superposition" }],
    } as ReturnType<typeof useSession.getState>;
    const shown = () =>
      state.timeline.map((item) => ("text" in item ? `${item.kind}: ${item.text}` : item.kind));
    const then = (event: Parameters<typeof reduce>[1]) => {
      state = { ...state, ...reduce(state, event) };
    };

    then({ type: "text_delta", delta: "From theoretical concepts to practical applications" });
    then({ type: "steer_accepted", text: "do a latest research search" });
    then({ type: "text_delta", delta: ". Here is what the results indicate." });

    expect(shown()).toEqual([
      "user: Explain superposition",
      "assistant: From theoretical concepts to practical applications. Here is what the results indicate.",
    ]);

    then({ type: "steer_read", count: 1 });
    // Nothing is still being written above the message: its cursor stayed there.
    expect(state.timeline.some((item) => item.kind === "assistant" && item.streaming)).toBe(false);

    then({ type: "text_delta", delta: "The newest results are" });
    expect(shown().slice(2)).toEqual([
      "user: do a latest research search",
      "assistant: The newest results are",
    ]);
  });

  it("reads them in the order they were sent, and leaves later ones waiting", () => {
    const state = {
      ...useSession.getState(),
      busy: true,
      timeline: [],
      waitingMessages: ["first", "second", "third"].map((text) => ({ id: text, text, own: true })),
    };

    const next = reduce(state, { type: "steer_read", count: 2 });

    expect(next.timeline).toMatchObject([{ text: "first" }, { text: "second" }]);
    expect(next.waitingMessages).toMatchObject([{ text: "third" }]);
  });

  it("shows a steered message replayed after a reconnect, with nothing pending", () => {
    const state = {
      ...useSession.getState(),
      busy: true,
      pendingSteers: [],
      timeline: [{ kind: "user" as const, id: "u1", text: "convert this" }],
    };

    const taken = {
      ...state,
      ...reduce(state, { type: "steer_accepted", text: "use metric units" }),
    };
    const next = reduce(taken, { type: "steer_read", count: 1 });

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
