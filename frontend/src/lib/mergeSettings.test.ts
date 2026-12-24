import { describe, expect, it } from "vitest";
import { rebase, sameSettings } from "./mergeSettings";

describe("rebase", () => {
  const base = {
    theme: "light",
    permissions: { rounds: 2, commands: { w1: ["npm test"] } as Record<string, string[]> },
    updated_at: 1,
  };

  it("keeps both an edit made here and a change made elsewhere", () => {
    const edited = { ...base, theme: "dark" };
    const current = {
      ...base,
      permissions: { ...base.permissions, commands: { w1: ["npm test"], w2: ["pytest"] } },
      updated_at: 2,
    };

    expect(rebase(base, edited, current)).toEqual({
      theme: "dark",
      permissions: { rounds: 2, commands: { w1: ["npm test"], w2: ["pytest"] } },
      updated_at: 2,
    });
  });

  it("merges inside one section, so neither side's edit is lost", () => {
    const edited = { ...base, permissions: { ...base.permissions, rounds: 4 } };
    const current = {
      ...base,
      permissions: { rounds: 2, commands: { w1: ["npm test", "npm run lint"] } },
    };

    expect(rebase(base, edited, current).permissions).toEqual({
      rounds: 4,
      commands: { w1: ["npm test", "npm run lint"] },
    });
  });

  it("does not bring back what was removed on either side", () => {
    const removedHere = { ...base, permissions: { rounds: 2, commands: {} } };
    expect(rebase(base, removedHere, { ...base, updated_at: 2 }).permissions.commands).toEqual({});

    const removedThere = { ...base, permissions: { rounds: 2, commands: {} }, updated_at: 2 };
    expect(rebase(base, { ...base, theme: "dark" }, removedThere).permissions.commands).toEqual({});
  });

  it("treats text the server trimmed as unchanged and keeps the space being typed", () => {
    const typing = { note: "Be brief. ", updated_at: 1 };
    const saved = { note: "Be brief.", updated_at: 2 };

    expect(sameSettings(typing.note, saved.note)).toBe(true);
    expect(rebase(typing, typing, saved)).toEqual({ note: "Be brief. ", updated_at: 2 });
  });
});
