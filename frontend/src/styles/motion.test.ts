import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Motion is applied broadly across the interface, which makes it easy to reach
 * for `transition: all` and never notice what else got swept in. The transcript
 * is the reason that matters: `.virtual-transcript-row` is repositioned with
 * `translateY(...)` on every scroll frame, so animating `transform` would smear
 * the entire list as the reader scrolls — a bug that looks like a performance
 * problem and is invisible in review.
 *
 * Read from disk rather than imported: Vitest stubs CSS modules with an empty
 * string, and the `?raw` query does not opt out of that.
 */
const STYLES = join(process.cwd(), "src", "styles");

function stylesheets(): { name: string; source: string }[] {
  return readdirSync(STYLES)
    .filter((name) => name.endsWith(".css"))
    .map((name) => ({
      name,
      // Comments stripped so the assertions test declarations, not the prose
      // documenting them — which names the very properties they ban.
      source: readFileSync(join(STYLES, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""),
    }));
}

describe("motion", () => {
  it("never uses the `all` keyword in a transition", () => {
    for (const { name, source } of stylesheets()) {
      expect(`${name}: ${/transition\s*:[^;}]*\ball\b/.test(source)}`).toBe(`${name}: false`);
    }
  });

  it("never transitions the virtualized transcript rows", () => {
    const chat = stylesheets().find((sheet) => sheet.name === "chat.css");
    expect(chat).toBeDefined();

    const rows = chat!.source
      .split("}")
      .filter((rule) => /\.transcript-item|\.virtual-transcript-row/.test(rule));

    expect(rows.length).toBeGreaterThan(0);
    for (const rule of rows) {
      expect(rule).not.toMatch(/transition\s*:/);
    }
  });

  it("defines the motion tokens the surfaces reference", () => {
    const tokens = stylesheets().find((sheet) => sheet.name === "tokens.css");

    expect(tokens!.source).toMatch(/--motion-fast\s*:/);
    expect(tokens!.source).toMatch(/--ease-standard\s*:/);
  });

  it("keeps a reduced-motion escape hatch that outranks every transition", () => {
    // Appearance → reduced motion and the OS-level preference both have to win
    // against rules declared later and more specifically, which is the one
    // legitimate use of `!important` here.
    const base = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");

    expect(base).toMatch(/prefers-reduced-motion:\s*reduce/);
    expect(base).toMatch(/\.reduced-motion\s+\*/);
    expect(base.match(/transition:\s*none\s*!important/g)?.length).toBeGreaterThanOrEqual(2);
  });
});
