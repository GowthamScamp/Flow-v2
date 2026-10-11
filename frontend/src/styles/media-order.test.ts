import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * A media query only overrides rules that come before it.
 *
 * Settings' narrow-width section picker was shown by `display: block` inside
 * `@media (max-width: 820px)`, then hidden again by a plain `display: none`
 * for the same selector further down the file. Equal specificity, later rule
 * wins: the picker never appeared, and a narrow window had no way to leave the
 * first settings section. This finds any top-level rule that re-declares, after
 * a media block, a property that block sets for the same selector.
 */
const STYLES = join(process.cwd(), "src", "styles");

interface Block {
  selector: string;
  body: string;
  start: number;
}

/** Top-level blocks, with nested at-rule bodies kept whole. */
function topLevel(source: string): Block[] {
  const blocks: Block[] = [];
  let depth = 0;
  let headStart = 0;
  let bodyStart = 0;
  for (let index = 0; index < source.length; index += 1) {
    const char = source[index];
    if (char === "{") {
      if (depth === 0) bodyStart = index + 1;
      depth += 1;
    } else if (char === "}") {
      depth -= 1;
      if (depth === 0) {
        blocks.push({
          selector: source.slice(headStart, bodyStart - 1).trim(),
          body: source.slice(bodyStart, index),
          start: headStart,
        });
        headStart = index + 1;
      }
    }
  }
  return blocks;
}

function properties(body: string): Set<string> {
  return new Set(
    body
      .split(";")
      .map((declaration) => declaration.split(":")[0]?.trim())
      .filter((name): name is string => Boolean(name) && !name.includes("{")),
  );
}

const sheets = readdirSync(STYLES)
  .filter((name) => name.endsWith(".css"))
  .map((name) => ({
    name,
    source: readFileSync(join(STYLES, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""),
  }));

describe("media query order", () => {
  it("never re-declares, after a media block, what the block overrides", () => {
    const problems: string[] = [];
    for (const { name, source } of sheets) {
      const blocks = topLevel(source);
      blocks.forEach((block, index) => {
        if (!block.selector.startsWith("@media")) return;
        for (const inner of topLevel(block.body)) {
          if (inner.selector.startsWith("@")) continue;
          const overridden = properties(inner.body);
          for (const later of blocks.slice(index + 1)) {
            if (later.selector !== inner.selector) continue;
            for (const property of properties(later.body)) {
              if (overridden.has(property)) {
                problems.push(`${name}: ${inner.selector} { ${property} } after ${block.selector}`);
              }
            }
          }
        }
      });
    }
    expect(problems).toEqual([]);
  });
});
