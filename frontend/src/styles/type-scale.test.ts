import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * The entry screens declare type through the scale, never beside it.
 *
 * Both hero headings used to be hand-tuned `clamp()` calls -- the landing one
 * reached 3.25rem, nearly twice `--text-3xl`, the largest step the scale
 * defines. Two things went wrong at once. The visual hierarchy no longer
 * matched anything else in the product, and the fluid `vw` middle term silently
 * opted those headings out of the Appearance -> font scale setting, which works
 * by scaling the root font size and therefore only moves rem values.
 *
 * Scoped to the screens a user meets first, where the drift happened and where
 * a token is always the right answer. Chrome elsewhere may still have reasons
 * to compute a size.
 */
const GUARDED = ["hub.css", "onboarding.css"];

/** Declarations that are legitimately not text, so the scale does not apply. */
const NON_TEXT = /^(?:--|line-height|letter-spacing)/;

function fontSizeDeclarations(file: string): string[] {
  const source = readFileSync(join(process.cwd(), "src", "styles", file), "utf8").replace(
    /\/\*[\s\S]*?\*\//g,
    "",
  );
  return [...source.matchAll(/(?<!-)font-size\s*:\s*([^;}]+)/g)]
    .map((match) => match[1].trim())
    .filter((value) => !NON_TEXT.test(value));
}

describe("type scale", () => {
  it.each(GUARDED)("%s sizes text only through --text-* tokens", (file) => {
    const rogue = fontSizeDeclarations(file).filter(
      (value) => !/^var\(--text-[a-z0-9]+\)$/.test(value),
    );

    expect(rogue).toEqual([]);
  });

  it("still sizes the entry headings, rather than passing by declaring nothing", () => {
    // Guards the guard: deleting every font-size would satisfy the rule above.
    for (const file of GUARDED) {
      expect(fontSizeDeclarations(file).length).toBeGreaterThan(0);
    }
  });

  it("sizes the report card's downloads like its title", () => {
    // With no size of their own they took the message text's 15px, larger than
    // the title and Open beside them.
    const chat = readFileSync(join(process.cwd(), "src", "styles", "chat.css"), "utf8");

    for (const part of ["-title", "-downloads button"]) {
      expect(chat).toMatch(
        new RegExp(`\\.report-card${part} \\{[^}]*font-size:\\s*var\\(--text-sm\\)`),
      );
    }
  });

  it("sizes the new-task greeting through the display step", () => {
    // The opening page is gone (2026-12-20); a new task's greeting is the one
    // display-size line in the product, and it scales with the font setting.
    const chat = readFileSync(join(process.cwd(), "src", "styles", "chat.css"), "utf8");

    expect(chat).toMatch(/\.conversation-empty h1 \{[^}]*font-size:\s*var\(--text-display\)/);
  });
});
