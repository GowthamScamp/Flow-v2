import { beforeEach, describe, expect, it } from "vitest";
import { MAX_QUEUED, useFollowups } from "./followups";

describe("the follow-up queue", () => {
  beforeEach(() => {
    localStorage.clear();
    useFollowups.setState({ queues: {}, paused: {} });
  });

  it("keeps messages in order, one conversation apart from another", () => {
    const queue = useFollowups.getState();
    expect(queue.enqueue("s1", "then email it")).toBe(true);
    expect(queue.enqueue("s1", "and file it")).toBe(true);
    expect(queue.enqueue("s2", "elsewhere")).toBe(true);

    expect(useFollowups.getState().takeNext("s1")?.text).toBe("then email it");
    expect(useFollowups.getState().takeNext("s1")?.text).toBe("and file it");
    expect(useFollowups.getState().takeNext("s1")).toBeNull();
    expect(
      useFollowups
        .getState()
        .hydrate("s2")
        .map((item) => item.text),
    ).toEqual(["elsewhere"]);
  });

  it("refuses an empty message and a full queue", () => {
    const queue = useFollowups.getState();
    expect(queue.enqueue("s1", "   ")).toBe(false);
    for (let index = 0; index < MAX_QUEUED; index += 1) {
      expect(useFollowups.getState().enqueue("s1", `step ${index}`)).toBe(true);
    }
    expect(useFollowups.getState().enqueue("s1", "one too many")).toBe(false);
  });

  it("survives a reload of the window", () => {
    useFollowups.getState().enqueue("s1", "after the reload");
    useFollowups.setState({ queues: {}, paused: {} });

    expect(
      useFollowups
        .getState()
        .hydrate("s1")
        .map((item) => item.text),
    ).toEqual(["after the reload"]);
  });

  it("puts a message that could not be sent back at the front", () => {
    const queue = useFollowups.getState();
    queue.enqueue("s1", "first");
    queue.enqueue("s1", "second");
    const first = useFollowups.getState().takeNext("s1");
    expect(first).not.toBeNull();
    if (first) useFollowups.getState().putBack("s1", first);

    expect(
      useFollowups
        .getState()
        .hydrate("s1")
        .map((item) => item.text),
    ).toEqual(["first", "second"]);
  });

  it("un-pauses once the queue is emptied", () => {
    const queue = useFollowups.getState();
    queue.enqueue("s1", "only one");
    queue.setPaused("s1", true);
    const [item] = useFollowups.getState().hydrate("s1");
    useFollowups.getState().remove("s1", item.id);

    expect(useFollowups.getState().paused.s1).toBe(false);
  });

  it("ignores stored data that is not a queue", () => {
    localStorage.setItem("flow:followups:s1", JSON.stringify({ not: "a list" }));
    expect(useFollowups.getState().hydrate("s1")).toEqual([]);
    localStorage.setItem("flow:followups:s2", "{broken");
    expect(useFollowups.getState().hydrate("s2")).toEqual([]);
  });
});
