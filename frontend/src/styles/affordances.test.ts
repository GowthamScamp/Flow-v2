import { readdirSync, readFileSync } from "node:fs";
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
  // Its four buttons rest behind one mark, which is what has to be painted.
  { sheet: "shell.css", selector: ".session-row-more", label: "conversation sidebar" },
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
          `${selector} in ${name} rests at opacity ${opacity[1]}`,
        ).toBeGreaterThanOrEqual(0.75);
      }
    });
  }

  it("hides a sidebar row's buttons only while the mark that stands for them shows", () => {
    // The same condition on both, so there is never a row with neither; and
    // only where a pointer can hover, or a touch screen could not reach them.
    const source = sheet("shell.css");
    const hover = /@media \(hover: hover\) \{((?:[^{}]*\{[^{}]*\})*)\s*\}/.exec(source)?.[1] ?? "";
    const resting = (part: string) =>
      rulesFor(hover).find(
        (rule) =>
          rule.selector.startsWith(".session-row:not(") && rule.selector.endsWith(` ${part}`),
      );
    const buttons = resting(".session-actions");
    const mark = resting(".session-row-more");
    expect(buttons?.body).toMatch(/opacity\s*:\s*0/);
    expect(buttons?.body).toMatch(/pointer-events\s*:\s*none/);
    expect(mark?.body).toMatch(/display\s*:\s*grid/);
    expect(mark?.selector.replace(".session-row-more", "")).toBe(
      buttons?.selector.replace(".session-actions", ""),
    );
    // Focus brings them back for the keyboard, and an open menu keeps them.
    expect(buttons?.selector).toContain(":focus-within");
    expect(buttons?.selector).toContain('[data-state="open"]');
    // Nowhere else are they hidden: `display: none` would take them from
    // the keyboard and from screen readers too.
    const outside = blocksFor(source.replace(hover, ""), ".session-actions").join(";");
    expect(outside).not.toMatch(/opacity|display\s*:\s*none|visibility/);
    expect(buttons?.body).not.toMatch(/display\s*:\s*none|visibility/);
  });

  it("does not hide the composer behind a fixed height", () => {
    // The empty prompt box rendered as a several-hundred-pixel slab because a
    // CSS floor held its padding box open and `scrollHeight` could never report
    // less. `Composer.tsx` owns the height; the stylesheet must not fight it.
    const body = blocksFor(sheet("chat.css"), ".composer-input").join(";");
    expect(/min-height\s*:/.test(body)).toBe(false);
    expect(/max-height\s*:/.test(body)).toBe(false);
  });
});

/**
 * A search field has to look like a field.
 *
 * The mode-home search was reported invisible, and it was: its wrapper declared
 * no border and no background, so nothing but a faint icon and a placeholder
 * marked it out. Every other inline search box in the app puts a border and a
 * `--ground` fill on either the wrapper or the input itself, which is why only
 * this one was ever reported.
 *
 * `.palette-search` is deliberately excluded: it is the full-width header of a
 * modal command palette, chromeless on purpose, and the dialog frames it.
 */
const SEARCH_FIELDS: { sheet: string; wrapper: string; label: string }[] = [
  { sheet: "shell.css", wrapper: ".session-search", label: "conversation list" },
  { sheet: "shell.css", wrapper: ".sidebar-search", label: "sidebar search" },
  { sheet: "artifacts.css", wrapper: ".source-filter", label: "research sources" },
  { sheet: "artifacts.css", wrapper: ".explorer-search", label: "workspace file search" },
  { sheet: "hub.css", wrapper: ".task-list-search", label: "all tasks" },
];

/** Declaration blocks paired with the selector list that introduced them. */
function rulesFor(source: string): { selector: string; body: string }[] {
  const out: { selector: string; body: string }[] = [];
  const pattern = /([^{}]+)\{([^{}]*)\}/g;
  let match: RegExpExecArray | null;
  while ((match = pattern.exec(source)) !== null) {
    out.push({ selector: match[1].trim(), body: match[2] });
  }
  return out;
}

/** A border that actually paints -- `border-radius` and `border: 0` do not. */
const VISIBLE_BORDER = /border(-(top|right|bottom|left))?\s*:\s*(?!0\b|none)/;
const VISIBLE_FILL = /background(-color)?\s*:\s*(?!transparent|none)/;

describe("search field affordances", () => {
  for (const { sheet: name, wrapper, label } of SEARCH_FIELDS) {
    it(`paints a visible field for ${label}`, () => {
      const rules = rulesFor(sheet(name)).filter((rule) => rule.selector.includes(wrapper));
      expect(
        rules.length,
        `${wrapper} has no rules in ${name}; the field has no styling of its own`,
      ).toBeGreaterThan(0);

      // Either the wrapper or the input may carry the chrome -- the explorer
      // puts it on the input, the sidebar on the wrapper. What matters is that
      // one of them does.
      const combined = rules.map((rule) => rule.body).join(";");
      expect(
        VISIBLE_BORDER.test(combined),
        `${wrapper} in ${name} declares no visible border`,
      ).toBe(true);
      expect(
        VISIBLE_FILL.test(combined),
        `${wrapper} in ${name} declares no fill, so it reads as page background`,
      ).toBe(true);
    });

    it(`lets the ${label} input shrink`, () => {
      // Without `min-width: 0` a flex item refuses to shrink below the input's
      // intrinsic width, so a narrow column overflows instead of adapting.
      const input = rulesFor(sheet(name)).find(
        (rule) => rule.selector.includes(wrapper) && /\binput\b/.test(rule.selector),
      );

      expect(input, `${wrapper} input has no rule in ${name}`).toBeDefined();
      expect(input?.body).toMatch(/min-width\s*:\s*0/);
    });
  }

  it("keeps the All tasks tools from styling bare inputs and labels", () => {
    // `.task-list-tools` holds both the search field and the "Select all"
    // checkbox. A selector ending in a bare `input` or `label` matches both,
    // and outranks `.select-all input` -- which is how, on the page this one
    // replaced, the checkbox ended up stretched to `width: 100%` and the
    // search field squeezed out of the header entirely.
    const rules = rulesFor(sheet("hub.css"));
    // Not vacuous: this watched a class that had been deleted with that page.
    expect(rules.some((rule) => rule.selector === ".task-list-tools")).toBe(true);
    for (const { selector } of rules) {
      expect(
        /\.task-list-(?:tools|page)\b[^,]*[\s>](?:input|label)\s*(?:,|$)/.test(selector),
        `"${selector}" also matches the Select all control`,
      ).toBe(false);
    }
  });
});

/**
 * `text-overflow: ellipsis` acts only on a line that does not wrap. Four rules
 * declared it with `overflow: hidden` but no `white-space: nowrap`, so the
 * truncation they were written for never happened -- a long branch name, path
 * or timestamp wrapped and grew its row instead of ending in an ellipsis.
 * Nothing about that is visible in review, and no behavioural test can see it.
 */
describe("text truncation", () => {
  it("completes every ellipsis with the properties it depends on", () => {
    const sheets = readdirSync(STYLES).filter((name) => name.endsWith(".css"));
    const incomplete: string[] = [];

    for (const name of sheets) {
      const source = sheet(name);
      const pattern = /([^{}]+)\{([^{}]*)\}/g;
      let match: RegExpExecArray | null;
      while ((match = pattern.exec(source)) !== null) {
        const body = match[2];
        if (!/text-overflow\s*:\s*ellipsis/.test(body)) continue;
        const hasClip = /overflow\s*:\s*hidden/.test(body);
        const hasNowrap = /white-space\s*:\s*nowrap/.test(body);
        if (!hasClip || !hasNowrap) {
          incomplete.push(`${name}: ${match[1].trim()}`);
        }
      }
    }

    expect(incomplete).toEqual([]);
  });
});

/**
 * Both of these fields render *inside* their panel's scroll container, so a
 * long result list or conversation history scrolled the very field you were
 * filtering with out of view. Sticky positioning is the only thing holding
 * them in place, and deleting it looks harmless in review.
 *
 * The sidebar field is docked in a wrapper rather than made sticky itself: its
 * own fill stops at the field's border, so rows would show through the gap
 * underneath as they scrolled past.
 */
const DOCKED_SEARCH: { sheet: string; selector: string; label: string }[] = [
  { sheet: "artifacts.css", selector: ".explorer-search", label: "workspace file search" },
  { sheet: "shell.css", selector: ".session-search-dock", label: "conversation sidebar" },
  { sheet: "artifacts.css", selector: ".source-list-dock", label: "research sources" },
];

describe("docked search fields", () => {
  for (const { sheet: name, selector, label } of DOCKED_SEARCH) {
    it(`keeps the ${label} field in view while its list scrolls`, () => {
      const rule = rulesFor(sheet(name)).find((r) => r.selector === selector);

      expect(rule, `${selector} has no rule in ${name}`).toBeDefined();
      expect(rule?.body).toMatch(/position\s*:\s*sticky/);
      expect(rule?.body).toMatch(/top\s*:\s*0/);
      // Transparent sticky headers let the list scroll through them.
      expect(rule?.body).toMatch(/background\s*:/);
    });
  }
});

/**
 * The composer's "Add to library" offer is the one control on the attachment
 * strip that does something, and it sits inside a container whose generic
 * `.attachment-strip button` rule deliberately strips all chrome off the
 * per-attachment remove control.
 *
 * That generic rule scores (0,1,1). A bare `.attachment-library` scores
 * (0,1,0), so it loses every declaration the two share -- regardless of which
 * comes later in the file. The offer would render as flat text beside the
 * status message, which is exactly the "a control nobody can see" failure this
 * file exists for, and no behavioural test can see it because the button is
 * found by its accessible name whether it is painted or not.
 */
describe("composer library offer", () => {
  const OFFER = ".attachment-library";

  function offerRules() {
    return rulesFor(sheet("chat.css")).filter((rule) => rule.selector.includes(OFFER));
  }

  it("paints as a button rather than as strip text", () => {
    const combined = offerRules()
      .map((rule) => rule.body)
      .join(";");

    expect(offerRules().length, `${OFFER} has no rules in chat.css`).toBeGreaterThan(0);
    expect(VISIBLE_BORDER.test(combined), `${OFFER} declares no visible border`).toBe(true);
    expect(VISIBLE_FILL.test(combined), `${OFFER} declares no fill of its own`).toBe(true);
  });

  it("outranks the rule that strips chrome off the remove control", () => {
    // Confirm the conflict is real before asserting the fix: if the generic
    // rule ever stops removing the chrome, this guard should be revisited
    // rather than quietly continuing to pass for the wrong reason.
    const generic = rulesFor(sheet("chat.css")).find(
      (rule) => rule.selector === ".attachment-strip button",
    );
    expect(generic, ".attachment-strip button no longer exists").toBeDefined();
    expect(generic!.body).toMatch(/border\s*:\s*0/);

    for (const rule of offerRules()) {
      expect(
        rule.selector.includes(".attachment-strip"),
        `"${rule.selector}" is less specific than .attachment-strip button and will lose`,
      ).toBe(true);
    }
  });
});

/**
 * Flexbox splits free space evenly between every `auto` margin in a line. A
 * row whose single trailing action carried `margin-left: auto` therefore looks
 * correct until a second action is added beside it — at which point the two
 * share the gap and the actions drift apart, with nothing in either rule
 * looking wrong on its own.
 */
describe("multi-action rows", () => {
  it("keeps the library row's actions together at the end", () => {
    const rules = rulesFor(sheet("artifacts.css"));
    const trailing = rules.find((rule) => rule.selector === ".library-list li > button");

    expect(trailing, ".library-list li > button no longer exists").toBeDefined();
    if (!/margin-left\s*:\s*auto/.test(trailing!.body)) return;

    const sibling = rules.find((rule) => rule.selector === ".library-list li > button + button");
    expect(
      sibling?.body,
      "a second row action inherits margin-left: auto and splits the gap",
    ).toMatch(/margin-left\s*:\s*0/);
  });
});
