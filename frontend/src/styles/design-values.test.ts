import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Component stylesheets take stacking order and colour from tokens.
 *
 * Nineteen different z-index literals once competed across the stylesheets,
 * each new layer picking a bigger number; raw hex colours ignored the theme.
 * Both now live in tokens.css/themes.css, and this keeps them there.
 */
const STYLES = join(process.cwd(), "src", "styles");
const TOKEN_FILES = new Set(["tokens.css", "themes.css"]);

function componentSheets(): { name: string; text: string }[] {
  return readdirSync(STYLES)
    .filter((name) => name.endsWith(".css") && !TOKEN_FILES.has(name))
    .map((name) => ({
      name,
      text: readFileSync(join(STYLES, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, ""),
    }));
}

describe("design values come from tokens", () => {
  it("uses the z-index scale instead of numeric literals", () => {
    const offenders = componentSheets().flatMap(({ name, text }) =>
      [...text.matchAll(/z-index:\s*-?\d+/g)].map((match) => `${name}: ${match[0]}`),
    );
    expect(offenders).toEqual([]);
  });

  it("uses colour tokens instead of hex literals", () => {
    const offenders = componentSheets().flatMap(({ name, text }) =>
      [...text.matchAll(/#[0-9a-f]{3,8}\b/gi)].map((match) => `${name}: ${match[0]}`),
    );
    expect(offenders).toEqual([]);
  });
});
