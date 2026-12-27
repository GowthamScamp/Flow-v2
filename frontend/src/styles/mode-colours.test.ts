import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Each mode has its own colour -- coral Work, plum Code, and honey for the
 * research Work does -- the same wherever it is drawn, and fixed: changing the
 * Appearance accent recolours the controls, never which mode is which (the
 * owner's review, 2026-11-14). Code's badge had no colour class at all, so in
 * the sidebar it was plain grey while the top bar's was coloured.
 *
 * Read from disk: Vitest stubs CSS imports with empty strings.
 */
function source(file: string): string {
  const path =
    file === "styles.css"
      ? join(process.cwd(), "src", file)
      : join(process.cwd(), "src", "styles", file);
  return readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
}

function rules(file: string): { selector: string; body: string }[] {
  return source(file)
    .split("}")
    .map((chunk) => {
      const [selector = "", body = ""] = chunk.split("{");
      return { selector: selector.replace(/\s+/g, " ").trim(), body };
    });
}

function hexOf(body: string, token: string): string | undefined {
  return new RegExp(`${token}:\\s*(#[0-9a-f]{6})`, "i").exec(body)?.[1];
}

function luminance(hex: string): number {
  const channel = (offset: number) => {
    const value = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

function contrast(a: string, b: string): number {
  const [high, low] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (high + 0.05) / (low + 0.05);
}

/** `color-mix(in srgb, colour share%, ground)` for two opaque colours. */
function mix(colour: string, ground: string, share: number): string {
  const channel = (offset: number) =>
    Math.round(
      parseInt(colour.slice(offset, offset + 2), 16) * share +
        parseInt(ground.slice(offset, offset + 2), 16) * (1 - share),
    )
      .toString(16)
      .padStart(2, "0");
  return `#${channel(1)}${channel(3)}${channel(5)}`;
}

const MODES = ["work", "research", "code"] as const;

describe("mode colours", () => {
  const root = rules("styles.css").find((item) => item.selector === ":where(:root)")?.body ?? "";
  const dark = rules("styles.css").find((item) => item.selector === ".dark")?.body ?? "";

  it("are three tokens, in both themes, and three different colours", () => {
    for (const body of [root, dark]) {
      const values = MODES.map((mode) => hexOf(body, `--mode-${mode}`));
      expect(values.every(Boolean)).toBe(true);
      expect(new Set(values).size).toBe(3);
    }
  });

  it("read clearly on their own tint over every family's grounds", () => {
    // Light and dark surfaces of all six families (themes.css), darkest and
    // lightest of each.
    const light = [
      "#ffffff",
      "#faf9f5",
      "#f0eee6",
      "#fbfbfa",
      "#eeeeeb",
      "#e9ecf7",
      "#e7ede4",
      "#efe8db",
      "#ebebeb",
    ];
    const darkGrounds = [
      "#1f1e1d",
      "#343431",
      "#0e1018",
      "#111214",
      "#222429",
      "#212637",
      "#202a23",
      "#29231c",
      "#242424",
    ];
    for (const mode of MODES) {
      const ink = hexOf(root, `--mode-${mode}`) ?? "";
      for (const ground of light) {
        expect(
          contrast(ink, mix(ink, ground, 0.13)),
          `${mode} on ${ground}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
      const lifted = hexOf(dark, `--mode-${mode}`) ?? "";
      for (const ground of darkGrounds) {
        expect(
          contrast(lifted, mix(lifted, ground, 0.13)),
          `${mode} on ${ground}`,
        ).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it("tell a project's icon apart in the sidebar, Work from Code", () => {
    const icon = (selector: string) =>
      rules("shell.css").find((item) => item.selector === selector)?.body ?? "";
    expect(icon(".project-row > svg")).toMatch(/var\(--mode-work\)/);
    expect(icon(".project-row.code > svg")).toMatch(/var\(--mode-code\)/);
  });

  it("are fixed: no theme family or accent sets them", () => {
    expect(source("themes.css")).not.toMatch(/--mode-(work|chat|research|code)\s*:/);
  });

  it("left 2.x's Chat token behind: nothing reads or declares --mode-chat", () => {
    for (const file of ["styles.css", "shell.css", "hub.css", "themes.css"]) {
      expect(source(file), file).not.toMatch(/--mode-chat\b/);
    }
  });

  it("colour each mode's badge, and nothing there reads the accent", () => {
    for (const mode of MODES) {
      for (const [file, selector] of [["shell.css", `.mode-badge.${mode}`]] as const) {
        const rule = rules(file).find((item) =>
          item.selector.split(",").some((part) => part.trim() === selector),
        );
        expect(rule?.body, `${file} ${selector}`).toMatch(
          new RegExp(`--mode:\\s*var\\(--mode-${mode}\\)`),
        );
      }
    }
    const painted = rules("shell.css").filter((item) =>
      item.selector.startsWith(".mode-badge:is("),
    );
    // One rule paints the badges.
    expect(painted).toHaveLength(1);
    for (const item of painted) {
      expect(item.body).toMatch(/var\(--mode\)/);
      expect(item.body).not.toMatch(/--accent|--success|--warning/);
    }
  });
});
