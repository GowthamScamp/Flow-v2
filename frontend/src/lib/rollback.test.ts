import { describe, expect, it } from "vitest";
import { rollbackOutcome, rollbackSummary } from "./rollback";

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
});
