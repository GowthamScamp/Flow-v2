import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Message text runs the way its own words do.
 *
 * Nothing said so, and Arabic and Hebrew were laid out from the left, with the
 * full stop at the wrong end. The lists, quotes, tables and code are marked in
 * the page itself (`MarkdownMessage.test.tsx`); the paragraphs are done here.
 */
const chat = readFileSync(join(process.cwd(), "src", "styles", "chat.css"), "utf8").replace(
  /\/\*[\s\S]*?\*\//g,
  "",
);

describe("text direction", () => {
  it("takes each paragraph's direction from its words, in questions and answers", () => {
    const rule = /([^{}]*)\{([^{}]*unicode-bidi:\s*plaintext[^{}]*)\}/.exec(chat);

    expect(rule?.[1]).toContain(".user-message");
    expect(rule?.[1]).toMatch(/\.markdown-message :is\(p, h1/);
    expect(rule?.[2]).toMatch(/text-align:\s*start/);
  });

  it("holds no message text to the left", () => {
    const held = [...chat.matchAll(/([^{}]*)\{([^{}]*)\}/g)]
      .filter(([, selector]) => /\.(?:markdown|user)-message/.test(selector))
      .filter(([, , body]) => /text-align:\s*left|(?:padding|border|margin)-left:/.test(body))
      .map(([, selector]) => selector.trim());

    expect(held).toEqual([]);
  });
});
