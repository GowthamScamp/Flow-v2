import { describe, expect, it } from "vitest";
import { formatAbsolute, formatRelative, plural } from "./time";

const NOW_MS = Date.UTC(2026, 9, 6, 12, 0, 0);
const NOW = NOW_MS / 1_000;

describe("formatRelative", () => {
  it("calls the last 45 seconds 'just now'", () => {
    expect(formatRelative(NOW - 30, NOW_MS)).toBe("just now");
    expect(formatRelative(NOW + 10, NOW_MS)).toBe("just now");
  });

  it("picks the largest whole unit", () => {
    expect(formatRelative(NOW - 5 * 60, NOW_MS)).toMatch(/5 minutes ago/);
    expect(formatRelative(NOW - 3 * 3_600, NOW_MS)).toMatch(/3 hours ago/);
    expect(formatRelative(NOW - 86_400, NOW_MS)).toMatch(/yesterday|1 day ago/);
  });

  it("returns nothing for a missing timestamp", () => {
    expect(formatRelative(Number.NaN, NOW_MS)).toBe("");
    expect(formatAbsolute(Number.NaN)).toBe("");
  });
});

describe("plural", () => {
  it("agrees with the count", () => {
    expect(plural(1, "message")).toBe("1 message");
    expect(plural(3, "message")).toBe("3 messages");
    expect(plural(0, "reply", "replies")).toBe("0 replies");
  });
});
