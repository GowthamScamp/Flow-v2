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

/** `--accent-soft` in light: 12% of the fill over a surface. */
const tinted = (fill: string, ground: string) =>
  `#${[1, 3, 5]
    .map((at) =>
      Math.round(
        parseInt(fill.slice(at, at + 2), 16) * 0.12 + parseInt(ground.slice(at, at + 2), 16) * 0.88,
      )
        .toString(16)
        .padStart(2, "0"),
    )
    .join("")}`;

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

const accents = [...themes.matchAll(/^\[data-accent="(\w+)"\] \{([^}]*)\}/gm)].map(
  ([, accent, body]) => ({ accent, body }),
);

describe("palettes", () => {
  it("are all found, so the checks below are not empty", () => {
    expect(palettes).toHaveLength(12);
    expect(accents).toHaveLength(5);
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

  it.each(palettes)("keep every link readable, whatever the accent: $name", ({ name, palette }) => {
    // `--accent` is the text's colour. On its own it clears every surface; on
    // the 12% tint of a chosen item, every surface such an item stands on.
    const light = name.endsWith("light");
    const family = palettes.find((item) => item.name === name.replace("dark", "light"))!.palette;
    const ramps = [
      { accent: "family default", ...ramp(family) },
      ...accents.map(({ accent, body }) => ({ accent, ...ramp(colours(body)) })),
    ];
    for (const { accent, fill, text } of ramps) {
      for (const surface of SURFACES) {
        const ground = palette[surface];
        expect(contrast(text, ground), `${accent} on --${surface}`).toBeGreaterThanOrEqual(4.5);
        if (!light || surface === "surface-subtle") continue;
        expect(
          contrast(text, tinted(fill, ground)),
          `${accent} on its tint on --${surface}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }

    function ramp(set: Record<string, string>) {
      return light
        ? { fill: set["flow-accent-600"], text: set.accent ?? set["flow-accent-600"] }
        : { fill: set["flow-accent-400"], text: set["flow-accent-400"] };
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
