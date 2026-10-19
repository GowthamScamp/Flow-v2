import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The Appearance previews stamp `data-accent` / `data-theme-family` on a small
 * element so it carries that palette's `--flow-accent-*` ramp. Painting it with
 * `var(--accent)` showed the *active* accent on every swatch: the alias is
 * computed on :root and inherited as a finished colour, so the element's own
 * ramp never reached it. These rules must resolve the ramp themselves.
 */
function previewRules(): { selector: string; body: string }[] {
  const source = readFileSync(join(process.cwd(), "src", "styles", "settings.css"), "utf8").replace(
    /\/\*[\s\S]*?\*\//g,
    "",
  );
  return source
    .split("}")
    .map((chunk) => {
      const [selector = "", body = ""] = chunk.split("{");
      return { selector: selector.trim(), body };
    })
    .filter(({ selector }) => /\.accent-swatch|\.theme-family-accent/.test(selector));
}

describe("colour previews", () => {
  it("never paint with the inherited accent alias", () => {
    const rules = previewRules();

    expect(rules.length).toBeGreaterThan(0);
    for (const rule of rules)
      expect(`${rule.selector}: ${rule.body}`).not.toMatch(/var\(--accent\)/);
  });

  it("use the step the page uses in each theme", () => {
    const rules = previewRules();
    const light = rules.find(
      (rule) => !rule.selector.includes(".dark") && /--swatch/.test(rule.body),
    );
    const dark = rules.find(
      (rule) => rule.selector.includes(".dark") && /--swatch/.test(rule.body),
    );

    expect(light?.body).toMatch(/--swatch:\s*var\(--flow-accent-600\)/);
    expect(light?.body).toMatch(/background:\s*var\(--swatch\)/);
    expect(dark?.body).toMatch(/--swatch:\s*var\(--flow-accent-400\)/);
  });
});
