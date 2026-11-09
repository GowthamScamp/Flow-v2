import { describe, expect, it } from "vitest";
import {
  ACTIVITY_PREFIX,
  activitySteps,
  isActivityStep,
  transcriptRowKeys,
  useActivityToggle,
} from "./activity";
import type { TimelineItem } from "./session";

function thinking(id: string): TimelineItem {
  return {
    kind: "thinking",
    id,
    text: "considering",
    streaming: false,
    tokens: null,
    startedAt: 1,
    endedAt: 2,
  };
}

function tool(id: string, name: string): TimelineItem {
  return { kind: "tool", id, toolCallId: `call-${id}`, name, args: {}, status: "ok" };
}

const user: TimelineItem = { kind: "user", id: "u1", text: "Explain black holes" };
const answer: TimelineItem = {
  kind: "assistant",
  id: "a1",
  text: "A black hole…",
  streaming: false,
};

describe("activity rows", () => {
  it("puts a reply's thinking, searches and page reads in one row", () => {
    // The owner's screenshot: Thought, web_search, Thought, fetch_page, …
    // each a row of its own.
    const timeline = [
      user,
      thinking("t1"),
      tool("s1", "web_search"),
      thinking("t2"),
      tool("f1", "fetch_page"),
      thinking("t3"),
      tool("f2", "fetch_page"),
      answer,
    ];

    expect(transcriptRowKeys(timeline)).toEqual(["u1", `${ACTIVITY_PREFIX}t1`, "a1"]);
    expect(activitySteps(timeline, "t1").map((item) => item.id)).toEqual([
      "t1",
      "s1",
      "t2",
      "f1",
      "t3",
      "f2",
    ]);
  });

  it("keeps edits and commands as cards of their own, between groups", () => {
    const timeline = [
      user,
      tool("r1", "read_file"),
      tool("w1", "edit_file"),
      tool("r2", "grep"),
      tool("c1", "run_command"),
      answer,
    ];

    expect(transcriptRowKeys(timeline)).toEqual([
      "u1",
      `${ACTIVITY_PREFIX}r1`,
      "w1",
      `${ACTIVITY_PREFIX}r2`,
      "c1",
      "a1",
    ]);
    expect(isActivityStep(tool("x", "write_file"))).toBe(false);
    expect(isActivityStep(tool("x", "web_search"))).toBe(true);
  });

  it("keeps a group's key as steps join it, so the row is not remounted", () => {
    const before = transcriptRowKeys([user, thinking("t1")]);
    const after = transcriptRowKeys([user, thinking("t1"), tool("s1", "web_search")]);

    expect(after).toEqual(before);
  });

  it("finds no steps for an id that is gone", () => {
    expect(activitySteps([user, answer], "t9")).toEqual([]);
  });

  it("collapses every block on the first press of the shortcut, then expands", () => {
    useActivityToggle.setState({ generation: 0, open: true });

    useActivityToggle.getState().toggleAll();
    expect(useActivityToggle.getState()).toMatchObject({ generation: 1, open: false });

    useActivityToggle.getState().toggleAll();
    expect(useActivityToggle.getState()).toMatchObject({ generation: 2, open: true });
  });

  it("opens every block when all are folded, as they are after a reply (B-189)", () => {
    useActivityToggle.setState({ generation: 0, open: true });
    document.body.innerHTML =
      '<button class="activity-head" aria-expanded="false"></button>' +
      '<button class="activity-head" aria-expanded="false"></button>';
    useActivityToggle.getState().toggleAll();
    expect(useActivityToggle.getState().open).toBe(true);

    document.body.innerHTML =
      '<button class="activity-head" aria-expanded="true"></button>' +
      '<button class="activity-head" aria-expanded="false"></button>';
    useActivityToggle.getState().toggleAll();
    expect(useActivityToggle.getState().open).toBe(false);
    document.body.innerHTML = "";
  });
});
