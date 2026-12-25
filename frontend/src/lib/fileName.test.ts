import { describe, expect, it } from "vitest";
import { fileNameOf } from "./fileName";

describe("fileNameOf", () => {
  it.each([
    ["Plan: Q3 / budget?", "Plan Q3  budget"],
    ["மாத அறிக்கை", "மாத அறிக்கை"],
    ["मासिक रिपोर्ट", "मासिक रिपोर्ट"],
    ["التقرير الشهري", "التقرير الشهري"],
    ["月次レポート", "月次レポート"],
    ["re\u0301sume\u0301", "r\u00e9sum\u00e9"],
  ])("keeps the letters of %s", (title, name) => {
    expect(fileNameOf(title, "flow-export")).toBe(name);
  });

  it("has a name for a title without any, and cuts a long one between letters", () => {
    expect(fileNameOf("?!  🙂", "flow-export")).toBe("flow-export");
    expect(fileNameOf("𠮷".repeat(70), "x")).toBe("𠮷".repeat(60));
  });
});
