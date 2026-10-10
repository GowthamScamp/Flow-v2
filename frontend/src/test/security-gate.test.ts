/**
 * Security grep gate (Phase 8.3).
 *
 * The renderer shows model output and text from web pages, so the rules that
 * keep that text inert are enforced here rather than remembered:
 *
 * - no HTML injection sinks: React's raw-HTML prop, `innerHTML`/`outerHTML`
 *   assignment, `insertAdjacentHTML`, `document.write`;
 * - no string-to-code: `eval`, `new Function`, string timers;
 * - Markdown goes through rehype-sanitize and never through rehype-raw;
 * - Mermaid stays in strict mode without HTML labels.
 *
 * The same sink and string-to-code rules cover the Electron main and preload
 * scripts. Test files are not shipped and are not scanned. The patterns are
 * assembled from pieces so that this file never matches itself.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

const FRONTEND = join(process.cwd(), "src");
const ELECTRON = join(process.cwd(), "..", "desktop", "electron");

function shipped(directory: string, extensions: string[]): string[] {
  return readdirSync(directory).flatMap((entry) => {
    const full = join(directory, entry);
    if (statSync(full).isDirectory()) {
      return entry === "test" || entry === "node_modules" ? [] : shipped(full, extensions);
    }
    if (/\.test\.[cm]?[jt]sx?$/.test(entry)) return [];
    return extensions.some((extension) => entry.endsWith(extension)) ? [full] : [];
  });
}

const assemble = (...parts: string[]) => parts.join("");

const SINKS: [string, RegExp][] = [
  ["React raw HTML prop", new RegExp(assemble("dangerously", "SetInnerHTML"))],
  ["innerHTML/outerHTML assignment", new RegExp(assemble("\\.(inner|outer)", "HTML\\s*\\+?="))],
  ["insertAdjacentHTML", new RegExp(assemble("insertAdjacent", "HTML"))],
  ["document.write", new RegExp(assemble("document\\.", "write(ln)?\\("))],
  ["eval", new RegExp(assemble("(^|[^.\\w])", "eval\\s*\\("))],
  ["new Function", new RegExp(assemble("new\\s+", "Function\\s*\\("))],
  ["string timer", new RegExp(assemble("set(Timeout|Interval)", "\\(\\s*[\"'`]"))],
];

function violations(files: string[], rules: [string, RegExp][]): string[] {
  const found: string[] = [];
  for (const file of files) {
    const lines = readFileSync(file, "utf8").split("\n");
    lines.forEach((line, index) => {
      for (const [name, pattern] of rules) {
        if (pattern.test(line)) {
          found.push(`${relative(process.cwd(), file)}:${index + 1} ${name}: ${line.trim()}`);
        }
      }
    });
  }
  return found;
}

const rendererFiles = shipped(FRONTEND, [".ts", ".tsx"]);
const electronFiles = shipped(ELECTRON, [".cjs", ".js", ".mjs", ".html"]);

describe("security gate", () => {
  it("scans the shipped renderer and Electron sources", () => {
    expect(rendererFiles.length).toBeGreaterThan(50);
    expect(electronFiles.length).toBeGreaterThan(1);
  });

  it("recognises each sink it forbids", () => {
    const samples = [
      assemble("<div dangerously", "SetInnerHTML={{ __html: x }} />"),
      assemble("node.inner", "HTML = text;"),
      assemble("node.outer", "HTML += text;"),
      assemble("node.insertAdjacent", "HTML('beforeend', x)"),
      assemble("document.", "write(x)"),
      assemble("const y = ", "eval(x)"),
      assemble("const f = new ", "Function('return 1')"),
      assemble("set", "Timeout('alert(1)', 10)"),
    ];
    for (const sample of samples) {
      expect(
        SINKS.some(([, pattern]) => pattern.test(sample)),
        sample,
      ).toBe(true);
    }
    // Ordinary code that only looks similar is not flagged.
    for (const sample of [
      "setTimeout(() => run(), 10)",
      "const medieval = 1;",
      "values.retrieval(x)",
      "element.textContent = text;",
    ]) {
      expect(
        SINKS.some(([, pattern]) => pattern.test(sample)),
        sample,
      ).toBe(false);
    }
  });

  it("has no HTML injection sink or string-to-code call in the renderer", () => {
    expect(violations(rendererFiles, SINKS)).toEqual([]);
  });

  it("has none in the Electron main and preload scripts either", () => {
    expect(violations(electronFiles, SINKS)).toEqual([]);
  });

  it("renders Markdown sanitized and never as raw HTML", () => {
    const raw = new RegExp(assemble("rehype-", "raw|rehype", "Raw"));
    expect(violations(rendererFiles, [["rehype-raw", raw]])).toEqual([]);
    const markdown = readFileSync(join(FRONTEND, "components", "MarkdownMessage.tsx"), "utf8");
    expect(markdown).toMatch(/import rehypeSanitize from "rehype-sanitize"/);
  });

  it("keeps Mermaid in strict mode without HTML labels", () => {
    const mermaid = readFileSync(join(FRONTEND, "components", "MermaidDiagram.tsx"), "utf8");
    expect(mermaid).toMatch(/securityLevel:\s*"strict"/);
    expect(mermaid).not.toMatch(/htmlLabels:\s*true/);
  });
});
