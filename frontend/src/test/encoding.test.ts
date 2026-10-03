/**
 * Source files must be BOM-less UTF-8 with no double-encoded characters.
 *
 * This is not hypothetical tidiness. A Windows PowerShell round-trip
 * (`Get-Content` decodes a BOM-less UTF-8 file as Windows-1252, `Set-Content
 * -Encoding utf8` writes it back as UTF-8) silently mangled every non-ASCII
 * character in `SettingsView.tsx`, and it shipped: every "Saving…" in the
 * Settings pane rendered as three garbage characters, as did the "·" separating
 * a workspace's permission mode from its execution profile.
 *
 * (The damaged forms are deliberately not quoted here. This file is scanned by
 * the same rule it defines, and a literal example would trip it.)
 *
 * Nothing caught it, because mojibake is still valid UTF-8 and still compiles.
 * Only someone reading the running app would notice. This test is that reader.
 *
 * Files are read from disk rather than imported: Vitest stubs CSS imports to an
 * empty string, and importing a `.tsx` would give the transformed module rather
 * than the bytes on disk — and the bytes are the whole point.
 */
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

// `process.cwd()`, matching styles/breakpoints.test.ts — Vitest does not always
// hand back a `file:` URL in `import.meta.url`, and `fileURLToPath` throws on it.
const SOURCE_ROOT = join(process.cwd(), "src");
const EXTENSIONS = [".ts", ".tsx", ".css"];
// Generated from the backend's OpenAPI schema, never hand-edited.
const SKIP = new Set(["generated.ts"]);

/**
 * Windows-1252's 0x80–0x9F block, the range where it differs from Latin-1 and
 * the reason this corruption is recognisable. Written out byte by byte because
 * the block has holes (0x81, 0x8D, 0x8F, 0x90, 0x9D are undefined) and a packed
 * string would silently shift every entry after each hole.
 */
const CP1252_HIGH: Record<string, number> = {
  "€": 0x80,
  "‚": 0x82,
  ƒ: 0x83,
  "„": 0x84,
  "…": 0x85,
  "†": 0x86,
  "‡": 0x87,
  ˆ: 0x88,
  "‰": 0x89,
  Š: 0x8a,
  "‹": 0x8b,
  Œ: 0x8c,
  Ž: 0x8e,
  "‘": 0x91,
  "’": 0x92,
  "“": 0x93,
  "”": 0x94,
  "•": 0x95,
  "–": 0x96,
  "—": 0x97,
  "˜": 0x98,
  "™": 0x99,
  š: 0x9a,
  "›": 0x9b,
  œ: 0x9c,
  ž: 0x9e,
  Ÿ: 0x9f,
};

const NON_ASCII_RUN = new RegExp("[^\u0000-\u007F]+", "gu");

function toCp1252(run: string): Uint8Array | null {
  const bytes = new Uint8Array(run.length);
  for (let i = 0; i < run.length; i += 1) {
    const character = run[i];
    const mapped = CP1252_HIGH[character];
    if (mapped !== undefined) {
      bytes[i] = mapped;
      continue;
    }
    const code = character.codePointAt(0) ?? 0;
    if (code > 0xff) return null; // Not representable — cannot be this corruption.
    bytes[i] = code;
  }
  return bytes;
}

/**
 * Runs of non-ASCII text that survive a cp1252 -> utf-8 round-trip, which is the
 * exact signature of the mis-decoding above.
 *
 * Correctly encoded text fails that round-trip and is never flagged: a lone
 * U+2014 becomes byte 0x97, which is not valid UTF-8 on its own. Real em-dashes,
 * curly quotes, and "·" therefore pass untouched.
 */
function doubleEncodedRuns(text: string): string[] {
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const found: string[] = [];
  for (const match of text.matchAll(NON_ASCII_RUN)) {
    const run = match[0];
    const bytes = toCp1252(run);
    if (!bytes) continue;
    try {
      if (decoder.decode(bytes) !== run) found.push(run);
    } catch {
      // Not valid UTF-8 once re-encoded — correctly stored text.
    }
  }
  return found;
}

function sourceFiles(directory: string): string[] {
  return readdirSync(directory).flatMap((entry) => {
    const full = join(directory, entry);
    if (statSync(full).isDirectory()) return sourceFiles(full);
    if (SKIP.has(entry)) return [];
    return EXTENSIONS.some((extension) => entry.endsWith(extension)) ? [full] : [];
  });
}

const files = sourceFiles(SOURCE_ROOT);

describe("source encoding", () => {
  it("finds the source files to check", () => {
    expect(files.length).toBeGreaterThan(30);
  });

  it("recognises this corruption, and only this corruption", () => {
    // The guard is worth nothing if it cannot tell damage from correct text.
    //
    // These fixtures are built from char codes rather than written literally, so
    // this file stays clean and the scan below can cover every source file with
    // no self-exclusion. An exclusion would be a hole in exactly the file most
    // likely to be edited when someone changes the rule.
    const mangledEllipsis = String.fromCharCode(0x00e2, 0x20ac, 0x00a6); // was "…"
    const mangledMiddot = String.fromCharCode(0x00c2, 0x00b7); // was "·"

    expect(doubleEncodedRuns(`"Saving${mangledEllipsis}"`)).toEqual([mangledEllipsis]);
    expect(doubleEncodedRuns(`mode ${mangledMiddot} profile`)).toEqual([mangledMiddot]);
    expect(doubleEncodedRuns('"Saving…" — a dash, a "quote", and mode · profile')).toEqual([]);
  });

  it("has no byte-order marks", () => {
    const withBom = files.filter((file) => {
      const head = readFileSync(file).subarray(0, 3);
      return head[0] === 0xef && head[1] === 0xbb && head[2] === 0xbf;
    });
    expect(withBom).toEqual([]);
  });

  it("has no double-encoded UTF-8", () => {
    const damaged = files.flatMap((file) => {
      const runs = doubleEncodedRuns(readFileSync(file, "utf8"));
      return runs.length ? [`${file}: ${runs.join(" ")}`] : [];
    });
    expect(damaged).toEqual([]);
  });
});
