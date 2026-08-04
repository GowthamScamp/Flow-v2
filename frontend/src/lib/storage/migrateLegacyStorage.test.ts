import { beforeEach, describe, expect, it } from "vitest";
import { migrateLegacyStorage } from "./migrateLegacyStorage";

describe("migrateLegacyStorage", () => {
  beforeEach(() => localStorage.clear());

  it("copies legacy values without deleting rollback data", () => {
    localStorage.setItem("code-chat:theme", "dark");
    localStorage.setItem("code-chat:last-session", "session-1");

    migrateLegacyStorage();

    expect(localStorage.getItem("orion:theme")).toBe("dark");
    expect(localStorage.getItem("orion:last-session")).toBe("session-1");
    expect(localStorage.getItem("code-chat:theme")).toBe("dark");
    expect(localStorage.getItem("orion:storage-schema")).toBe("1");
  });

  it("never overwrites an Orion preference", () => {
    localStorage.setItem("code-chat:theme", "light");
    localStorage.setItem("orion:theme", "system");

    migrateLegacyStorage();

    expect(localStorage.getItem("orion:theme")).toBe("system");
  });

  it("moves the old global composer draft into the coding draft context", () => {
    localStorage.setItem("orion:prompt-draft:global", "preserve this draft");

    migrateLegacyStorage();

    expect(localStorage.getItem("orion:prompt-draft:draft%3Acoding")).toBe(
      "preserve this draft"
    );
  });
});
