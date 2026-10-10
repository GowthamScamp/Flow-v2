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

  it("declares --accent-ink before the accent blocks that override it", () => {
    // Stylesheet order is load-bearing here and invisible in review.
    // main.tsx loads tokens.css, then themes.css, then styles.css. `:root` and
    // `[data-accent="amber"]` have the same specificity, so whichever is
    // declared last wins -- putting the base in styles.css silently reverted
    // the amber light-mode override to white, which is the ~3.4:1 contrast
    // failure the token exists to prevent.
    const tokens = stylesheets().find((sheet) => sheet.name === "tokens.css");
    const themes = stylesheets().find((sheet) => sheet.name === "themes.css");
    const base = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8");

    expect(tokens!.source).toMatch(/--accent-ink\s*:/);
    expect(themes!.source).toMatch(/--accent-ink\s*:/);
    expect(base).not.toMatch(/--accent-ink\s*:/);
  });

  it("gives the accents whose fill cannot carry white a dark ink in both themes", () => {
    // Filled controls use the 600 step in light and dark alike, so the ink must
    // not change with the theme. Dark-only overrides were written for the
    // lighter 400 step and put dark text on dark fills once fills moved to 600.
    const themes = stylesheets().find((sheet) => sheet.name === "themes.css")!.source;
    const rules = themes.split("}");
    for (const accent of ["amber", "teal"]) {
      const base = rules.find((rule) =>
        new RegExp(`\\[data-accent="${accent}"\\]\\s*\\{`).test(rule),
      );
      expect(base, accent).toMatch(/--accent-ink/);
    }
    expect(rules.filter((rule) => /\.dark/.test(rule) && /--accent-ink/.test(rule))).toEqual([]);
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
