import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Every design token a stylesheet reads must actually be declared somewhere.
 *
 * `var(--nope)` with no fallback is not a no-op and it is not a build error:
 * the declaration becomes invalid at computed-value time, so an inherited
 * property silently takes its parent's value and a non-inherited one takes the
 * initial value. Nothing warns, and the rule looks perfectly correct in the
 * file.
 *
 * That is exactly how `.source-preview .source-url.invalid { color: var(--muted) }`
 * survived: `--muted` was never defined anywhere in the codebase, `color`
 * inherits, and the parent `.source-url` is `var(--accent)` -- so an invalid
 * research source URL rendered in the accent colour, identical to a valid one,
 * and the class distinguished nothing at all.
 *
 * Read from disk rather than through the bundler: Vitest stubs CSS module
 * imports with empty strings, so an assertion made against an imported
 * stylesheet passes no matter what the file says.
 */
const STYLES = join(process.cwd(), "src", "styles");
const SRC = join(process.cwd(), "src");

/** Tokens the browser or the host page supplies, which we must not demand. */
const EXTERNAL = new Set<string>([]);

function stylesheets(): { name: string; text: string }[] {
  const files = [
    ...readdirSync(STYLES)
      .filter((name) => name.endsWith(".css"))
      .map((name) => ({ name, path: join(STYLES, name) })),
    ...readdirSync(SRC)
      .filter((name) => name.endsWith(".css"))
      .map((name) => ({ name, path: join(SRC, name) })),
  ];
  return files.map(({ name, path }) => ({
    name,
    // Strip comments so prose mentioning a token never counts as a definition.
    text: readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, ""),
  }));
}

function declared(): Set<string> {
  const names = new Set<string>();
  for (const { text } of stylesheets()) {
    for (const match of text.matchAll(/(^|[;{\s])(--[a-z0-9-]+)\s*:/gi)) {
      names.add(match[2]);
    }
  }
  return names;
}

/** Every `var(--x)` read, with the file and token that read it. */
function references(): { file: string; token: string; fallback: boolean }[] {
  return stylesheets().flatMap(({ name, text }) =>
    [...text.matchAll(/var\(\s*(--[a-z0-9-]+)\s*(,)?/gi)].map((match) => ({
      file: name,
      token: match[1],
      fallback: Boolean(match[2]),
    })),
  );
}

describe("design tokens", () => {
  it("finds both sides, so the assertions below are not vacuous", () => {
    // Without this a refactor that broke either regex would leave an empty set
    // compared against an empty set, which passes and proves nothing.
    expect(declared().size).toBeGreaterThan(40);
    expect(references().length).toBeGreaterThan(200);
    expect(declared().has("--text-faint")).toBe(true);
  });

  it("declares every token any stylesheet reads", () => {
    const known = declared();
    const missing = references()
      .filter((ref) => !ref.fallback && !known.has(ref.token) && !EXTERNAL.has(ref.token))
      .map((ref) => `${ref.file}: var(${ref.token})`);

    expect([...new Set(missing)]).toEqual([]);
  });
});
