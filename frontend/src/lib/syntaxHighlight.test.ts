import { describe, expect, it } from "vitest";
import { highlightCode, resolveHighlightLanguage } from "./syntaxHighlight";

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
    expect(lines?.flat().map((token) => token.content).join("")).toBe(
      "const answer: number = 42"
    );
    expect(lines?.flat().some((token) => Boolean(token.color))).toBe(true);
  });

  it("does not run the highlighter on exceptionally large blocks", async () => {
    expect(await highlightCode("x".repeat(200_001), "javascript", true)).toBeNull();
  });
});
