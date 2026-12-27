import { beforeAll, describe, expect, it } from "vitest";
import { highlightCode, resolveHighlightLanguage } from "./syntaxHighlight";

// Shiki loads lazily: the first highlightCode call pulls in shiki/core, the
// JavaScript regex engine, two themes, and a grammar. Alone that costs ~300ms,
// but under the full suite's parallel workers it contended past the 5s default
// and failed the run - a release gate reddening for a reason unrelated to the
// change under test. Warm it once here, with a timeout sized for the cold load,
// so the assertions below stay fast and deterministic. Raising the global
// testTimeout instead would only have hidden the next genuinely slow test.
beforeAll(async () => {
  await highlightCode("const warm = 1", "ts", true);
}, 60_000);

describe("syntaxHighlight", () => {
  it("normalizes common aliases into the explicit language catalog", () => {
    expect(resolveHighlightLanguage("TS")).toBe("typescript");
    expect(resolveHighlightLanguage("bash")).toBe("shellscript");
    expect(resolveHighlightLanguage("ps1")).toBe("powershell");
    expect(resolveHighlightLanguage("docker")).toBe("dockerfile");
  });

  it("uses plain text for unsupported languages", async () => {
    expect(resolveHighlightLanguage("brainfuck")).toBeNull();
    expect(await highlightCode("+++[>+++<-]", "brainfuck", true)).toBeNull();
  });

  it("highlights a supported language with the JavaScript regex engine", async () => {
    const lines = await highlightCode("const answer: number = 42", "ts", true);

    expect(lines).not.toBeNull();
    expect(
      lines
        ?.flat()
        .map((token) => token.content)
        .join(""),
    ).toBe("const answer: number = 42");
    expect(lines?.flat().some((token) => Boolean(token.color))).toBe(true);
  });

  it("colours the words for the page's theme, comments readable in both", async () => {
    const comment = async (dark: boolean) =>
      (await highlightCode("# weighted sum", "python", dark))?.[0][0].color?.toLowerCase();

    // GitHub's own dark comment (#6a737d) was about 3.7:1 on a code box.
    expect(await comment(true)).toBe("#8b949e");
    expect(await comment(false)).toBe("#6a737d");
  });

  it("leaves a very long line plain, whole, and highlights the rest", async () => {
    const long = `const packed = "${"x".repeat(20_000)}";`;
    const started = performance.now();
    const lines = await highlightCode(`const a = 1;\n${long}`, "ts", true);
    // It took over ten seconds, with the window frozen.
    expect(performance.now() - started).toBeLessThan(2_000);
    expect(lines?.[0].length).toBeGreaterThan(1);
    expect(lines?.[1].map((token) => token.content)).toEqual([long]);
  });

  it("does not run the highlighter on exceptionally large blocks", async () => {
    expect(await highlightCode("x".repeat(60_001), "javascript", true)).toBeNull();
  });
});
