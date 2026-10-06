import { describe, expect, it } from "vitest";
import { reduce, useSession, type SessionState } from "./session";
import type { RestoredMessage } from "../ws/events";

function blank(): SessionState {
  return { ...useSession.getState(), timeline: [] };
}

const history: RestoredMessage[] = [
  {
    role: "user",
    content: "First",
    name: null,
    tool_call_id: null,
    tool_calls: [],
    seq: 0,
    run_id: "run-a",
  },
  {
    role: "assistant",
    content: "Answer",
    name: null,
    tool_call_id: null,
    tool_calls: [],
    seq: 1,
    reasoning: "Thinking it through",
  },
  {
    role: "user",
    content: "Second, edited",
    name: null,
    tool_call_id: null,
    tool_calls: [],
    seq: 4,
    branch: { index: 1, count: 2, siblings: [2, 4] },
  },
];

describe("conversation branches", () => {
  it("restores seqs, branches, runs and kept thinking", () => {
    const state = { ...blank(), ...reduce(blank(), { type: "history_replaced", history }) };
    const kinds = state.timeline.map((item) => item.kind);
    expect(kinds).toEqual(["user", "thinking", "assistant", "user"]);
    const [first, thinking, , edited] = state.timeline;
    expect(first.kind === "user" && first.runId).toBe("run-a");
    expect(thinking.kind === "thinking" && thinking.streaming).toBe(false);
    expect(edited.kind === "user" && edited.branch?.siblings).toEqual([2, 4]);
  });

  it("gives a live prompt its stored seq and branch when the turn is saved", () => {
    const state = {
      ...blank(),
      timeline: [{ kind: "user" as const, id: "u", text: "Hi" }],
    };
    const next = reduce(state, {
      type: "turn_persisted",
      userSeq: 6,
      runId: "run-b",
      branch: { index: 2, count: 3, siblings: [0, 3, 6] },
    });
    const item = next.timeline?.[0];
    expect(item?.kind === "user" && [item.seq, item.runId, item.branch?.count]).toEqual([
      6,
      "run-b",
      3,
    ]);
  });
});
