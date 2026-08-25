import { beforeEach, describe, expect, it } from "vitest";
import { migrateLegacyStorage } from "./migrateLegacyStorage";

describe("migrateLegacyStorage", () => {
  beforeEach(() => localStorage.clear());

  it("copies legacy values without deleting rollback data", () => {
    localStorage.setItem("code-chat:theme", "dark");
    localStorage.setItem("code-chat:last-session", "session-1");

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:theme")).toBe("dark");
    expect(localStorage.getItem("friday:last-session")).toBe("session-1");
    expect(localStorage.getItem("code-chat:theme")).toBe("dark");
    expect(localStorage.getItem("friday:storage-schema")).toBe("2");
  });

  it("upgrades preferences from the immediately preceding Orion release", () => {
    localStorage.setItem("orion:theme", "dark");
    localStorage.setItem("orion:theme-family", "forest");
    localStorage.setItem("orion:last-session", "session-9");
    localStorage.setItem("orion:workbench-ui", '{"artifactOpen":true}');

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:theme")).toBe("dark");
    expect(localStorage.getItem("friday:theme-family")).toBe("forest");
    expect(localStorage.getItem("friday:last-session")).toBe("session-9");
    expect(localStorage.getItem("friday:workbench-ui")).toBe('{"artifactOpen":true}');
    // Rollback data is left intact, as with the older generation.
    expect(localStorage.getItem("orion:theme")).toBe("dark");
  });

  it("prefers the newest generation when two legacy sets exist", () => {
    localStorage.setItem("code-chat:theme", "light");
    localStorage.setItem("orion:theme", "dark");

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:theme")).toBe("dark");
  });

  it("carries over per-session composer drafts, which cannot be listed by name", () => {
    localStorage.setItem("orion:prompt-draft:draft%3Aresearch", "half-written question");
    localStorage.setItem("orion:prompt-draft:session-4", "unsent message");

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:prompt-draft:draft%3Aresearch")).toBe(
      "half-written question"
    );
    expect(localStorage.getItem("friday:prompt-draft:session-4")).toBe("unsent message");
  });

  it("never overwrites an open Friday preference", () => {
    localStorage.setItem("code-chat:theme", "light");
    localStorage.setItem("friday:theme", "system");

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:theme")).toBe("system");
  });

  it("moves the old global composer draft into the coding draft context", () => {
    localStorage.setItem("friday:prompt-draft:global", "preserve this draft");

    migrateLegacyStorage();

    expect(localStorage.getItem("friday:prompt-draft:draft%3Acoding")).toBe(
      "preserve this draft"
    );
  });
});
