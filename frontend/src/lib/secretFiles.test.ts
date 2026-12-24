import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { isSecretPath } from "./secretFiles";

const SERVER = readFileSync(
  join(process.cwd(), "..", "backend", "app", "sandbox", "protected.py"),
  "utf8",
);

/** The quoted names in one of the server's lists. */
function listed(name: string): string[] {
  const start = SERVER.indexOf(`\n${name} = `);
  expect(start).toBeGreaterThan(-1);
  const body = SERVER.slice(start, SERVER.indexOf("\n\n", start + 1)).split("\n_", 2);
  // A list ends where the next constant starts, whichever comes first.
  const text = body[0] || `_${body[1]}`;
  return [...text.matchAll(/"([^"]+)"/g)].map((match) => match[1]);
}

describe("secret files", () => {
  it("knows every name, ending and folder the server protects", () => {
    const names = listed("_SECRET_NAMES");
    const endings = listed("_SECRET_SUFFIXES");
    const folders = listed("_SECRET_DIRS");
    const templates = listed("_ENV_TEMPLATES");
    expect(names).toContain(".env");
    expect(endings).toContain(".pem");
    expect(folders).toContain(".ssh");
    expect(templates).toContain(".env.example");

    expect(names.filter((name) => !isSecretPath(`app/${name}`))).toEqual([]);
    expect(endings.filter((ending) => !isSecretPath(`certs/server${ending}`))).toEqual([]);
    expect(folders.filter((folder) => !isSecretPath(`${folder}/anything`))).toEqual([]);
    expect(templates.filter((name) => isSecretPath(name))).toEqual([]);
  });

  it("is not fooled by case, slashes or trailing dots, and leaves other files alone", () => {
    expect(isSecretPath("App\\.ENV")).toBe(true);
    expect(isSecretPath("app/.env.")).toBe(true);
    expect(isSecretPath(".env.production")).toBe(true);
    expect(isSecretPath("src/environment.ts")).toBe(false);
    expect(isSecretPath("docs/keyboard.md")).toBe(false);
    expect(isSecretPath("")).toBe(false);
  });
});
