import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The interface responds at two widths and no others — see the comment block in
 * tokens.css for what each tier means. A media prelude cannot read a custom
 * property, so nothing in the CSS itself stops a third value appearing; before
 * this test there were four (720/760/820/1100), and settings.css carried two
 * overlapping blocks that restated the same rules with different values.
 */
const SANCTIONED = new Set(["820px", "1100px"]);

function widthQueries(): { file: string; value: string }[] {
  const roots = [join(process.cwd(), "src", "styles"), join(process.cwd(), "src")];
  const files = new Map<string, string>();
  for (const root of roots) {
    for (const name of readdirSync(root)) {
      if (name.endsWith(".css")) files.set(join(root, name), name);
    }
  }

  return [...files].flatMap(([path, name]) => {
    const source = readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    return [...source.matchAll(/@media[^{]*?\(\s*(?:max|min)-width\s*:\s*([^)]+?)\s*\)/g)].map(
      (match) => ({ file: name, value: match[1] }),
    );
  });
}

describe("breakpoints", () => {
  it("uses only the two sanctioned widths", () => {
    const rogue = widthQueries().filter((query) => !SANCTIONED.has(query.value));

    expect(rogue).toEqual([]);
  });

  it("does not orphan the third workspace card in the two-column tier", () => {
    // The landing has exactly three cards. Dropping to two columns without
    // spanning the last one leaves it alone on a half-width row, which is what
    // the three-column default was written to avoid.
    const source = readFileSync(join(process.cwd(), "src", "styles", "hub.css"), "utf8").replace(
      /\/\*[\s\S]*?\*\//g,
      "",
    );
    // Take everything from the 1100px prelude to the start of the next tier;
    // the guard only needs to know the rule lives inside this block.
    const start = source.search(/@media[^{]*\(\s*max-width\s*:\s*1100px\s*\)/);
    expect(start, "no 1100px tier in hub.css").toBeGreaterThan(-1);
    const rest = source.slice(start + 1);
    const next = rest.search(/@media/);
    const tier = next === -1 ? rest : rest.slice(0, next);

    expect(tier).toMatch(/\.workflow-card:last-child\s*\{[^}]*grid-column\s*:\s*1\s*\/\s*-1/);
  });

  it("still responds at both tiers", () => {
    // A test that only bans values would also pass if every media query were
    // deleted, which would be a far worse regression than a stray width.
    const values = new Set(widthQueries().map((query) => query.value));

    expect(values).toEqual(SANCTIONED);
  });

  it("keeps the JS compact switch on the same width as the CSS", () => {
    // The sidebar and artifact panel become drawers in `Workbench.tsx` via
    // `useMediaQuery`, while their drawer styling lives in shell.css. If the
    // two drift apart there is a band where one has switched and the other
    // has not, and the layout is simply broken there.
    const workbench = readFileSync(
      join(process.cwd(), "src", "components", "Workbench.tsx"),
      "utf8",
    );

    expect(workbench).toMatch(/useMediaQuery\(\s*"\(max-width:\s*1100px\)"\s*\)/);
  });
});
