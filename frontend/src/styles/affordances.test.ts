import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Row actions have to be visible without hovering.
 *
 * Rename and delete were reported missing three times from three different
 * surfaces, and each time they were present in the DOM and styled `opacity: 0`
 * until the pointer landed on the row. A control nobody can see is a control
 * that does not exist, and nothing in the test suite noticed, because every
 * behavioural test finds the button by its accessible name whether it is
 * painted or not.
 *
 * `.message-actions` was a fourth instance, found later: copy and retry sat at
 * `opacity: 0` in chat.css while this test watched only the other two
 * surfaces. Guarding one surface at a time is how the fourth happened, so any
 * new row-action strip belongs in the list below.
 *
 * Read from disk rather than imported: Vitest stubs CSS modules with an empty
 * string, and the `?raw` query does not opt out of that.
 */
const STYLES = join(process.cwd(), "src", "styles");

/** Comments stripped, so the prose explaining a rule cannot satisfy it. */
function sheet(name: string): string {
  return readFileSync(join(STYLES, name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
}

/** Every declaration block whose selector list mentions `selector`. */
function blocksFor(source: string, selector: string): string[] {
  const blocks: string[] = [];
  const pattern = /([^{}]+)\{([^{}]*)\}/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(source)) !== null) {
    if (match[1].includes(selector)) blocks.push(match[2]);
  }
  return blocks;
}

const SURFACES: { sheet: string; selector: string; label: string }[] = [
  { sheet: "shell.css", selector: ".session-actions", label: "conversation sidebar" },
  { sheet: "artifacts.css", selector: ".tree-actions", label: "file explorer" },
  { sheet: "chat.css", selector: ".message-actions", label: "transcript message" },
];

describe("row action affordances", () => {
  for (const { sheet: name, selector, label } of SURFACES) {
    it(`keeps ${label} actions painted at rest`, () => {
      const blocks = blocksFor(sheet(name), selector);
      expect(blocks.length).toBeGreaterThan(0);

      for (const body of blocks) {
        const opacity = /(?:^|;)\s*opacity\s*:\s*([\d.]+)/.exec(body);
        if (!opacity) continue;
        // Anything this faint is indistinguishable from absent on the dark
        // surfaces these rows sit on.
        expect(
          Number.parseFloat(opacity[1]),
          `${selector} in ${name} rests at opacity ${opacity[1]}`
        ).toBeGreaterThanOrEqual(0.75);
      }
    });
  }

  it("does not hide the composer behind a fixed height", () => {
    // The empty prompt box rendered as a several-hundred-pixel slab because a
    // CSS floor held its padding box open and `scrollHeight` could never report
    // less. `Composer.tsx` owns the height; the stylesheet must not fight it.
    const body = blocksFor(sheet("chat.css"), ".composer-input").join(";");
    expect(/min-height\s*:/.test(body)).toBe(false);
    expect(/max-height\s*:/.test(body)).toBe(false);
  });
});
