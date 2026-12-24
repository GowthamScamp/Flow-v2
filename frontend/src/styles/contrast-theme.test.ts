import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * A Windows contrast theme keeps what is focused, chosen and open visible.
 *
 * It paints over every background and border colour and drops shadows, and
 * that is all most of these states were made of: arrowing through Ctrl+K
 * showed no chosen row, and a field in Settings no focus.
 */
const styles = readFileSync(join(process.cwd(), "src", "styles.css"), "utf8").replace(
  /\/\*[\s\S]*?\*\//g,
  "",
);
const block = styles.slice(styles.indexOf("@media (forced-colors: active)"));

/** What a rule in the block outlines, by its selector. */
const outlined = [...block.matchAll(/([^{};]+)\{([^{}]*outline:\s*(?!0|none)[^{}]*)\}/g)].map(
  ([, selector, body]) => ({ selector: selector.trim(), important: body.includes("!important") }),
);

describe("Windows contrast themes", () => {
  it("outlines the focus everywhere, over the rules that take an outline away", () => {
    const focus = outlined.find((rule) => rule.selector === ":focus-visible");

    expect(focus?.important).toBe(true);
  });

  it("outlines what is selected, pressed or open", () => {
    const states = outlined.find((rule) => rule.selector.includes('[aria-selected="true"]'));

    for (const state of ['[aria-pressed="true"]', "button[aria-current]", ".session-row.active"]) {
      expect(states?.selector).toContain(state);
    }
    expect(states?.important).toBe(true);
  });

  it("draws the Thinking switch's knob, which was only a background", () => {
    expect(block).toMatch(
      /\.composer-menu-switch > button > i \{\s*background: ButtonText !important;/,
    );
  });
});
