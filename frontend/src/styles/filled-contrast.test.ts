import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The label on a filled button stays readable, at rest and under the pointer,
 * for every accent someone can choose. The hover used the lighter 500 step,
 * which put white text at about 3:1 on Forest and Sand.
 *
 * Read from disk: Vitest stubs CSS imports with empty strings.
 */
const css = (file: string) =>
  readFileSync(join(process.cwd(), "src", "styles", file), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");

const rgb = (hex: string) => [1, 3, 5].map((at) => parseInt(hex.slice(at, at + 2), 16));

function luminance(colour: number[]): number {
  const [r, g, b] = colour.map((value) => {
    const share = value / 255;
    return share <= 0.04045 ? share / 12.92 : ((share + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: number[], b: number[]): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

/** Every ramp someone can choose, with the ink and the hover that go with it. */
function ramps() {
  const base = css("tokens.css");
  const read = (body: string, token: string) =>
    new RegExp(`${token}:\\s*([^;]+);`).exec(body)?.[1].trim();
  const fallback = {
    ink: read(base, "--accent-ink") ?? "",
    hover: read(base, "--accent-fill-hover") ?? "",
  };
  return [...css("themes.css").matchAll(/^\[data-(?:theme-family|accent)="(\w+)"\] \{([^}]*)\}/gm)]
    .filter(([, , body]) => read(body, "--flow-accent-600"))
    .map(([, name, body]) => ({
      name,
      fill: read(body, "--flow-accent-600") ?? "",
      ink: read(body, "--accent-ink") ?? fallback.ink,
      hover: read(body, "--accent-fill-hover") ?? fallback.hover,
    }));
}

describe("filled buttons", () => {
  it("find every family and accent, so the check below is not empty", () => {
    expect(ramps().map((ramp) => ramp.name)).toEqual(
      expect.arrayContaining(["flow", "forest", "sand", "mono", "blue", "teal", "amber", "rose"]),
    );
  });

  it.each(ramps())("carry their label at 4.5:1 on $name, at rest and hovered", (ramp) => {
    const mix = /var\(--flow-accent-600\) (\d+)%, (#[0-9a-f]{6})\)/.exec(ramp.hover);
    if (!mix) throw new Error(`${ramp.name}: cannot read ${ramp.hover}`);
    const share = Number(mix[1]) / 100;
    const other = rgb(mix[2]);
    const hovered = rgb(ramp.fill).map((value, at) => value * share + other[at] * (1 - share));

    expect(contrast(rgb(ramp.fill), rgb(ramp.ink))).toBeGreaterThanOrEqual(4.5);
    expect(contrast(hovered, rgb(ramp.ink))).toBeGreaterThanOrEqual(4.5);
  });

  it("use that hover, not a lighter step", () => {
    expect(css("globals.css")).toMatch(
      /\.primary-action:hover:not\(:disabled\) \{\s*background: var\(--accent-fill-hover\)/,
    );
  });
});
