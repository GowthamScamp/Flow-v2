import { describe, expect, it } from "vitest";
import { hasMath, normalizeMath } from "./markdownMath";

describe("normalizeMath", () => {
  it("turns the delimiters models use into remark-math's", () => {
    expect(normalizeMath("Energy is $E = mc^2$ here")).toBe("Energy is $$E = mc^2$$ here");
    expect(normalizeMath("inline \\(a+b\\) end")).toBe("inline $$a+b$$ end");
    expect(normalizeMath("\\[x^2\\]")).toContain("$$\nx^2\n$$");
  });

  it("leaves prices alone", () => {
    const prices = "It costs $5 and $10, or $ 3 each.";
    expect(normalizeMath(prices)).toBe(prices);
    expect(hasMath(normalizeMath(prices))).toBe(false);
  });

  it("never touches code", () => {
    const code = "Use `$HOME/bin` and\n```sh\necho $PATH $USER\n```";
    expect(normalizeMath(code)).toBe(code);
  });
});
