import { describe, expect, it } from "vitest";
import type { ArtifactRecord } from "../api/types";
import { rollbackOutcome, rollbackSummary, withoutRollback, withRollback } from "./rollback";

describe("rollbackSummary", () => {
  it("names the files it removes, five at most", () => {
    const remove = ["a", "b", "c", "d", "e", "f", "g"].map((name) => `${name}.ts`);
    const said = rollbackSummary({ restore: [], remove, changed_since: [] });

    expect(said).toContain("7 files removed.");
    expect(said).toContain("Removed: a.ts, b.ts, c.ts, d.ts, e.ts and 2 more.");
  });

  it("says what it keeps because the snapshot does not hold it", () => {
    const said = rollbackSummary({
      restore: ["a.ts"],
      remove: [],
      changed_since: [],
      left_out: [".env"],
    });

    expect(said).toContain("because the snapshot does not hold them: .env.");
    expect(said).not.toContain("Removed:");
  });

  it("names apart what cannot be saved first, such as a file grown too large", () => {
    const said = rollbackSummary({
      restore: ["a.ts"],
      remove: [],
      changed_since: [],
      left_out: [".env", "app.db"],
      unsaved: ["app.db"],
    });

    expect(said).toContain("because the snapshot does not hold them: .env.");
    expect(said).toContain("because what is in them now cannot be saved first: app.db.");
  });

  it("does not call it unchanged when Flow cannot tell", () => {
    const plan = { restore: ["a.ts"], remove: [], changed_since: [] };

    expect(rollbackSummary({ ...plan, since_unknown: true }, true)).toMatch(
      /^Flow cannot tell what was changed since/,
    );
    expect(rollbackSummary(plan, true)).not.toContain("cannot tell");
  });
});

describe("rollbackOutcome", () => {
  it("says which files were kept", () => {
    expect(
      rollbackOutcome("Rolled back", { restored: 2, removed: ["x"], left_out: [".env"] }),
    ).toBe(
      "Rolled back: 2 files restored, 1 removed. " +
        "Kept as they are, because the snapshot does not hold them: .env.",
    );
  });

  it("says when there is more to undo, and only then", () => {
    const result = { restored: 1, removed: [], undo_commit: "abc1234" };

    expect(rollbackOutcome("Roll back undone", result, true)).toBe(
      "Roll back undone: 1 file restored. There is more to undo: choose Undo roll back again.",
    );
    // Every roll back has an undo; that is not "more".
    expect(rollbackOutcome("Rolled back", result)).toBe("Rolled back: 1 file restored.");
  });
});

describe("the turn's record", () => {
  const artifacts = [
    { id: "turn-r1", run_id: "r1", kind: "turn_checkpoint", metadata: {} },
    { id: "c1", run_id: "r1", kind: "file_checkpoint", metadata: {} },
  ] as unknown as ArtifactRecord[];

  it("is not rolled back when no file changed", () => {
    expect(withRollback(artifacts, "r1", null)).toBe(artifacts);
  });

  it("stays rolled back until the last roll back is undone", () => {
    const twice = withRollback(artifacts, "r1", "second");
    const once = withoutRollback(twice, "r1", "first");

    expect(once[0].metadata).toMatchObject({ undo_commit: "first" });
    expect(once[0].metadata.rolled_back_at).toEqual(expect.any(Number));
    expect(once[1].metadata.reverted).toBe(true);
    expect(withoutRollback(once, "r1", null)).toEqual(artifacts);
  });
});
