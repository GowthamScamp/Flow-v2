import { describe, expect, it } from "vitest";
import { reduce } from "./session";
import type { SessionState, ThinkingCard } from "./session";

/**
 * How chain of thought moves through the transcript.
 *
 * The invariant underneath all of it: reasoning is its own timeline item and
 * never joins the assistant message, because that message is replayed to the
 * model as history on the next turn.
 */

function blank(): SessionState {
  return { timeline: [], usage: null } as unknown as SessionState;
}

function apply(state: SessionState, ...events: Parameters<typeof reduce>[1][]): SessionState {
  return events.reduce(
    (current, event) => ({ ...current, ...reduce(current, event) }) as SessionState,
    state,
  );
}

function thinking(state: SessionState): ThinkingCard | undefined {
  return state.timeline.find((item) => item.kind === "thinking") as ThinkingCard | undefined;
}

describe("reasoning timeline", () => {
  it("collects consecutive reasoning deltas into one card", () => {
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "first " },
      { type: "reasoning_delta", delta: "second" },
    );

    expect(state.timeline).toHaveLength(1);
    expect(thinking(state)?.text).toBe("first second");
    expect(thinking(state)?.streaming).toBe(true);
  });

  it("keeps reasoning out of the assistant message", () => {
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "let me check" },
      { type: "text_delta", delta: "The answer." },
    );

    const assistant = state.timeline.find((item) => item.kind === "assistant");
    expect(assistant).toMatchObject({ text: "The answer." });
    expect(thinking(state)?.text).toBe("let me check");
  });

  it("seals the thinking card when the first answer token arrives", () => {
    // Not at turn_end: the timer should stop when thinking stopped, not when
    // the whole answer finished streaming.
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "hmm" },
      { type: "text_delta", delta: "Done." },
    );

    expect(thinking(state)?.streaming).toBe(false);
    expect(thinking(state)?.endedAt).not.toBeNull();
  });

  it("stops the timer on a turn that never produced an answer", () => {
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "half a thou" },
      { type: "turn_end", stopped: true },
    );

    expect(thinking(state)?.streaming).toBe(false);
    expect(thinking(state)?.endedAt).not.toBeNull();
  });

  it("upgrades the card to an exact count when the provider reports one", () => {
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "thinking hard" },
      {
        type: "usage",
        usage: { prompt_tokens: 5, completion_tokens: 40, total_tokens: 45, reasoning_tokens: 33 },
        context_tokens: 45,
        context_budget: 8_000,
      },
    );

    expect(thinking(state)?.tokens).toBe(33);
    expect(state.usage).toEqual({ context: 45, budget: 8_000, estimated: false });
  });

  it("leaves the count approximate when no split is reported", () => {
    // null is the card's signal to derive and mark an approximation, so it must
    // survive a usage event that carries no reasoning_tokens.
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "thinking hard" },
      {
        type: "usage",
        usage: { prompt_tokens: 5, completion_tokens: 40, total_tokens: 45 },
        context_tokens: 45,
        context_budget: 8_000,
      },
    );

    expect(thinking(state)?.tokens).toBeNull();
    expect(state.usage).toEqual({ context: 45, budget: 8_000, estimated: false });
  });

  it("starts a second card for a later thinking phase in the same turn", () => {
    const state = apply(
      blank(),
      { type: "reasoning_delta", delta: "first thought" },
      { type: "text_delta", delta: "partial" },
      { type: "reasoning_delta", delta: "second thought" },
    );

    const cards = state.timeline.filter((item) => item.kind === "thinking");
    expect(cards).toHaveLength(2);
  });
});
