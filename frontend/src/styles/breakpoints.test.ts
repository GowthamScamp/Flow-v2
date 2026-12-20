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
