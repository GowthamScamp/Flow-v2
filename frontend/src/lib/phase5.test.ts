import { beforeEach, describe, expect, it } from "vitest";
import { completedMentions, removeMention } from "../components/mentions";
import { byRecentUse, rememberWorkspace } from "./recentWorkspaces";
import { ALL_PERMISSION_MODES, PERMISSION_MODES } from "./permissionModes";
import { reduce, useSession, type SessionState } from "../store/session";

describe("mention chips", () => {
  it("lists completed mentions once, in order, and not the one being typed", () => {
    expect(completedMentions("fix @src/a.ts and @lib/b.py then @src/a.ts again @partial")).toEqual([
      "src/a.ts",
      "lib/b.py",
    ]);
    expect(completedMentions("mail me@example.com ")).toEqual([]);
  });

  it("removes every occurrence of a mention", () => {
    expect(removeMention("look at @a.ts and @b.ts then @a.ts ok", "a.ts")).toBe(
      "look at and @b.ts then ok",
    );
  });
});

describe("recent workspaces", () => {
  beforeEach(() => localStorage.clear());

  it("puts the most recently used first and keeps the rest in order", () => {
    const items = [{ id: "a" }, { id: "b" }, { id: "c" }];
    rememberWorkspace("c");
    rememberWorkspace("b");
    expect(byRecentUse(items).map((item) => item.id)).toEqual(["b", "c", "a"]);
  });
});

describe("permission modes", () => {
  it("names stored values the way people see them", () => {
    // Full auto is a workspace option in Settings, not one click away on the picker.
    expect(PERMISSION_MODES.map((mode) => mode.id)).toEqual([
      "ask_only",
      "strict",
      "supervised",
      "auto_edit",
    ]);
    // The words the approval picker shows for each mode.
    const label = Object.fromEntries(ALL_PERMISSION_MODES.map((item) => [item.id, item.label]));
    expect(label).toEqual({
      ask_only: "Ask",
      strict: "Plan",
      supervised: "Edit",
      auto_edit: "Auto",
      full: "Full auto",
    });
  });
});

describe("verification cards", () => {
  function blank(): SessionState {
    return { ...useSession.getState(), timeline: [] };
  }

  it("updates one card per round from running to its result", () => {
    let state = blank();
    state = {
      ...state,
      ...reduce(state, {
        type: "verification",
        status: "running",
        round: 1,
        checks: [{ name: "test", command: "npm test" }],
      }),
    };
    state = {
      ...state,
      ...reduce(state, {
        type: "verification",
        status: "failed",
        round: 1,
        checks: [{ name: "test", command: "npm test", ok: false, exit_code: 1, output: "x" }],
      }),
    };
    const cards = state.timeline.filter((item) => item.kind === "verification");
    expect(cards).toHaveLength(1);
    expect(cards[0].kind === "verification" && cards[0].status).toBe("failed");
  });
});
