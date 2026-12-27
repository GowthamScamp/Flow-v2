import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Every palette stays readable, in light and in dark: each step of text clears
 * 4.5:1 (WCAG AA) on each surface it can stand on.
 *
 * Read from disk: Vitest stubs CSS imports with empty strings.
 */
const css = (...file: string[]) =>
  readFileSync(join(process.cwd(), "src", ...file), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

const SURFACES = ["ground", "surface", "surface-raised", "surface-subtle"] as const;
const TEXT = ["text", "text-soft", "text-faint"] as const;

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const share = parseInt(hex.slice(at, at + 2), 16) / 255;
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

/** The colours a rule sets, by token. */
const colours = (body: string) =>
  Object.fromEntries(
    [...body.matchAll(/--([a-z0-9-]+):\s*(#[0-9a-f]{6});/g)].map(([, token, hex]) => [token, hex]),
  );

const themes = css("styles", "themes.css");
const palettes = [
  ...[...themes.matchAll(/^\[data-theme-family="(\w+)"\] \{([^}]*)\}/gm)].map(([, name, body]) => ({
    name: `${name}, light`,
    palette: colours(body),
  })),
  ...[...themes.matchAll(/^\.dark \[data-theme-family="(\w+)"\] \{([^}]*)\}/gm)].map(
    ([, name, body]) => ({ name: `${name}, dark`, palette: colours(body) }),
  ),
];

describe("palettes", () => {
  it("are all found, so the checks below are not empty", () => {
    expect(palettes).toHaveLength(12);
  });

  it.each(palettes)("keep every text readable on every surface: $name", ({ palette }) => {
    for (const surface of SURFACES) {
      for (const text of TEXT) {
        expect(
          contrast(palette[text], palette[surface]),
          `--${text} on --${surface}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("keep the default's links readable on every surface, in light and in dark", () => {
    const ramp = colours(/:root \{([^}]*)\}/.exec(css("styles", "tokens.css"))?.[1] ?? "");
    for (const [name, step] of [
      ["flow, light", "flow-accent-600"],
      ["flow, dark", "flow-accent-400"],
    ]) {
      const palette = palettes.find((item) => item.name === name)?.palette ?? {};
      for (const surface of SURFACES) {
        expect(
          contrast(ramp[step], palette[surface]),
          `${name}, ${surface}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("let every family paint its own light colours, not the default's (B-311)", () => {
    // styles.css loads after themes.css, and `:root` ties with an attribute.
    const page = css("styles.css");
    expect(page).toMatch(/\n:where\(:root\) \{[^}]*--ground:/);
    expect(page).not.toMatch(/(^|\n):root \{/);
  });

  it("preview the default exactly as the page is painted", () => {
    // styles.css paints it; themes.css repeats it for the picker's swatch.
    const page = css("styles.css");
    const painted = (selector: string) => {
      const start = page.indexOf(`\n${selector} {`);
      return colours(page.slice(start, page.indexOf("}", start)));
    };
    for (const [selector, name] of [
      [":where(:root)", "flow, light"],
      [".dark", "flow, dark"],
    ]) {
      const shown = palettes.find((item) => item.name === name)?.palette ?? {};
      for (const token of [...SURFACES, ...TEXT, "line", "line-strong"]) {
        expect(painted(selector)[token], `${name} --${token}`).toBe(shown[token]);
      }
    }
  });
});
