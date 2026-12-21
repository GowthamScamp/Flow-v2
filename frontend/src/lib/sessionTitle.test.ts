import { describe, expect, it } from "vitest";
import { isPlaceholderTitle, readableTitle } from "./sessionTitle";

describe("readableTitle", () => {
  it("names an untitled Work task and Code session in the app's words", () => {
    expect(readableTitle({ title: "(untitled)", mode: "chat" }).title).toBe("Untitled task");
    expect(readableTitle({ title: "(untitled)", mode: "research" }).title).toBe("Untitled task");
    expect(readableTitle({ title: "(untitled)", mode: "coding" }).title).toBe("Untitled session");
    expect(readableTitle({ title: "  ", mode: "coding" }).title).toBe("Untitled session");
  });

  it("leaves a real title alone", () => {
    const item = { title: "Tidy Downloads", mode: "chat" };
    expect(readableTitle(item)).toBe(item);
  });
});

describe("isPlaceholderTitle", () => {
  it("knows the made-up titles, so renaming starts empty", () => {
    expect(isPlaceholderTitle("Untitled task")).toBe(true);
    expect(isPlaceholderTitle("Untitled session")).toBe(true);
    expect(isPlaceholderTitle("(untitled)")).toBe(true);
    expect(isPlaceholderTitle("Tidy Downloads")).toBe(false);
  });
});
