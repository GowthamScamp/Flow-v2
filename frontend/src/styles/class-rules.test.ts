import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * Every class a component names has a rule.
 *
 * `.secondary-action` was named by eight buttons -- Projects' Create, the
 * conversation export and Cancel buttons, `<Button>`'s default variant -- and
 * defined nowhere, so each rendered as a bare browser button (B-120). No
 * behavioural test could notice: they find a button by its name, styled or not.
 *
 * Only the static part of a `className` is checked: a token built from an
 * interpolation (`toast-${level}`) is skipped. Components use no Tailwind
 * utilities; if that changes, the utility belongs in HOOKS with a reason.
 */
const SRC = join(process.cwd(), "src");

/** Names that are hooks for another selector or a test, never styled alone. */
const HOOKS: Record<string, string> = {
  idle: "ModelStatus's resting tone: the dot's default colour is the idle one",
  "local-model-settings": "a test hook on the Local model settings stack",
  "session-hit": "marks a search result; the row is styled by .session-row",
  "sidebar-close": "a test hook; the button is styled by .icon-button",
  "ui-empty": "EmptyState's own name; .hub-empty beside it does the styling",
};

function files(dir: string, suffix: string): string[] {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return files(path, suffix);
    return entry.name.endsWith(suffix) ? [path] : [];
  });
}

function definedClasses(): Set<string> {
  const css = files(SRC, ".css")
    .map((path) => readFileSync(path, "utf8").replace(/\/\*[\s\S]*?\*\//g, ""))
    .join("\n");
  return new Set([...css.matchAll(/\.(-?[_a-zA-Z][\w-]*)/g)].map((match) => match[1]));
}

function usedClasses(): Map<string, Set<string>> {
  const used = new Map<string, Set<string>>();
  const components = files(join(SRC, "components"), ".tsx").filter(
    (path) => !path.includes(".test."),
  );
  for (const path of components) {
    const source = readFileSync(path, "utf8");
    for (const match of source.matchAll(/className=(?:"([^"]*)"|\{\s*`([^`]*)`\s*\})/g)) {
      const literal = (match[1] ?? match[2]).replace(/\S*\$\{[^}]*\}\S*/g, " ");
      for (const token of literal.split(/\s+/)) {
        if (!/^-?[_a-zA-Z][\w-]*$/.test(token)) continue;
        const name = path.slice(SRC.length + 1).replace(/\\/g, "/");
        used.set(token, (used.get(token) ?? new Set()).add(name));
      }
    }
  }
  return used;
}

describe("class rules", () => {
  it("gives every static class a component names a CSS rule", () => {
    const defined = definedClasses();
    const missing = [...usedClasses()]
      .filter(([token]) => !defined.has(token) && !(token in HOOKS))
      .map(([token, where]) => `.${token} (${[...where].sort().join(", ")})`);

    expect(missing).toEqual([]);
  });

  it("lists only hooks that are still used and still unstyled", () => {
    const defined = definedClasses();
    const used = usedClasses();
    const stale = Object.keys(HOOKS).filter((token) => !used.has(token) || defined.has(token));

    expect(stale).toEqual([]);
  });
});
