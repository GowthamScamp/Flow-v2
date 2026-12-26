import { beforeEach, describe, expect, it } from "vitest";
import { migrateLegacyStorage } from "./migrateLegacyStorage";

describe("migrateLegacyStorage", () => {
  beforeEach(() => localStorage.clear());

  it("copies legacy values without deleting rollback data", () => {
    localStorage.setItem("code-chat:theme", "dark");
    localStorage.setItem("code-chat:last-session", "session-1");

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:theme")).toBe("dark");
    expect(localStorage.getItem("flow:last-session")).toBe("session-1");
    expect(localStorage.getItem("code-chat:theme")).toBe("dark");
    expect(localStorage.getItem("flow:storage-schema")).toBe("4");
  });

  it("upgrades preferences from the Orion release", () => {
    localStorage.setItem("orion:theme", "dark");
    localStorage.setItem("orion:theme-family", "forest");
    localStorage.setItem("orion:last-session", "session-9");
    localStorage.setItem("orion:workbench-ui", '{"artifactOpen":true}');

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:theme")).toBe("dark");
    expect(localStorage.getItem("flow:theme-family")).toBe("forest");
    expect(localStorage.getItem("flow:last-session")).toBe("session-9");
    expect(localStorage.getItem("flow:workbench-ui")).toBe('{"artifactOpen":true}');
    // Rollback data is left intact, as with the older generation.
    expect(localStorage.getItem("orion:theme")).toBe("dark");
  });

  it("upgrades every preference from the immediately preceding release", () => {
    localStorage.setItem("friday:theme", "light");
    localStorage.setItem("friday:accent", "teal");
    localStorage.setItem("friday:theme-family", "friday");
    localStorage.setItem("friday:prompt-draft:session-7", "unsent");
    localStorage.setItem("friday.research.options", '{"preset":"deep"}');

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:theme")).toBe("light");
    expect(localStorage.getItem("flow:accent")).toBe("teal");
    // The default family was renamed with the product.
    expect(localStorage.getItem("flow:theme-family")).toBe("flow");
    expect(localStorage.getItem("flow:prompt-draft:session-7")).toBe("unsent");
    expect(localStorage.getItem("flow.research.options")).toBe('{"preset":"deep"}');
    expect(localStorage.getItem("friday:theme")).toBe("light");
  });

  it("prefers the newest generation when two legacy sets exist", () => {
    localStorage.setItem("code-chat:theme", "light");
    localStorage.setItem("orion:theme", "dark");

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:theme")).toBe("dark");
  });

  it("carries over per-session composer drafts, which cannot be listed by name", () => {
    localStorage.setItem("orion:prompt-draft:draft%3Awork", "half-written question");
    localStorage.setItem("orion:prompt-draft:session-4", "unsent message");

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:prompt-draft:draft%3Awork")).toBe("half-written question");
    expect(localStorage.getItem("flow:prompt-draft:session-4")).toBe("unsent message");
  });

  it("moves the box a new research task had into Work's, below what is there, once", () => {
    localStorage.setItem("flow:storage-schema", "3");
    localStorage.setItem("friday:prompt-draft:draft%3Aresearch", "Why is the sea salty?");
    localStorage.setItem("flow:prompt-draft:draft%3Awork", "Tidy my notes");

    migrateLegacyStorage();
    const box = () => localStorage.getItem("flow:prompt-draft:draft%3Awork");
    expect(box()).toBe("Tidy my notes\n\nWhy is the sea salty?");

    // Sent since. The older copy, kept for a rollback, must not bring it back.
    localStorage.removeItem("flow:prompt-draft:draft%3Awork");
    migrateLegacyStorage();
    expect(box()).toBeNull();
  });

  it("never overwrites a Flow preference", () => {
    localStorage.setItem("code-chat:theme", "light");
    localStorage.setItem("friday:theme", "dark");
    localStorage.setItem("flow:theme", "system");

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:theme")).toBe("system");
  });

  it("moves the old global composer draft into the coding draft context", () => {
    localStorage.setItem("friday:prompt-draft:global", "preserve this draft");

    migrateLegacyStorage();

    expect(localStorage.getItem("flow:prompt-draft:draft%3Acoding")).toBe("preserve this draft");
  });
});
