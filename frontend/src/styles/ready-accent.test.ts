import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Whatever says a model or service is connected and ready follows the
 * Appearance accent, as the Think pill and the web search picker beside it do.
 * These were the success green, so changing the colour recoloured the composer
 * except for the model's dot, and left the web search chip green (the owner's
 * review, 2026-11-14). Outcomes -- tests passed, lines added, approve --
 * stay green, so success and failure can never take the same colour.
 *
 * Read from disk: Vitest stubs CSS imports with empty strings.
 */
function rules(file: string): { selector: string; body: string }[] {
  const source = readFileSync(join(process.cwd(), "src", "styles", file), "utf8").replace(
    /\/\*[\s\S]*?\*\//g,
    "",
  );
  return source.split("}").map((chunk) => {
    const [selector = "", body = ""] = chunk.split("{");
    return { selector: selector.replace(/\s+/g, " ").trim(), body };
  });
}

function rule(file: string, selector: string): string {
  const found = rules(file).find((item) =>
    item.selector.split(",").some((s) => s.trim() === selector),
  );
  if (!found) throw new Error(`${file}: no rule for ${selector}`);
  return found.body;
}

const READY: [string, string][] = [
  ["shell.css", ".model-status.ok .model-status-dot"],
  ["shell.css", ".capability-chip.capability-ok"],
  ["hub.css", ".hub-health.ready i"],
  ["hub.css", ".mode-health i.ready"],
  ["hub.css", ".research-capability.verified"],
  ["hub.css", ".research-capability.verified > svg"],
  ["settings.css", ".health-pill.healthy"],
];

describe("ready and connected states", () => {
  it.each(READY)("%s %s takes the accent, not the success green", (file, selector) => {
    const body = rule(file, selector);
    expect(body).toMatch(/var\(--accent\)/);
    expect(body).not.toMatch(/var\(--success\)/);
  });

  it("colour text with a share of the text colour, so every accent clears 4.5:1", () => {
    for (const [file, selector] of [
      ["shell.css", ".capability-chip.capability-ok"],
      ["settings.css", ".health-pill.healthy"],
    ]) {
      expect(rule(file, selector)).toMatch(
        /(^|[;\s])color:\s*color-mix\(in srgb, var\(--accent\) 70%, var\(--text\)\)/,
      );
    }
  });

  it("give Chat the accent wherever its mode is drawn, as Code has", () => {
    const badge = rule("shell.css", ".mode-badge.chat");
    expect(badge).toBe(rule("shell.css", ".mode-badge.code"));
    expect(badge).toMatch(/color:\s*color-mix\(in srgb, var\(--accent\) 70%, var\(--text\)\)/);
    for (const file of ["shell.css", "hub.css"]) {
      const chat = rules(file).filter((item) => /\.chat\b/.test(item.selector));
      for (const item of chat) expect(`${item.selector}: ${item.body}`).not.toMatch(/--success/);
    }
  });

  it("leave outcomes green", () => {
    expect(rule("chat.css", ".tool-card-dot.ok")).toMatch(/var\(--success\)/);
    expect(rule("artifacts.css", ".diff-added")).toMatch(/var\(--success\)/);
  });
});

describe("the code block's bar", () => {
  it("keeps its buttons together on the right instead of spreading them", () => {
    const header = rule("chat.css", ".code-block header");
    expect(header).not.toMatch(/space-between/);
    expect(rule("chat.css", ".code-block header > span")).toMatch(/margin-right:\s*auto/);
  });
});
