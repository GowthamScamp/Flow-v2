/**
 * `@` mentions in the composer: finding the token under the caret and replacing it.
 *
 * The placeholder has advertised "Ask, @file, or use /commands…" for as long as
 * the composer has existed, and `@file` did nothing at all — only `/` was ever
 * handled. This is the parsing half of making that true, kept separate from the
 * component because the edge cases (an email address, a caret in the middle of
 * a word, a path with slashes) are where the behaviour is decided.
 */

export interface MentionToken {
  /** What has been typed after the `@`, which may be empty. */
  query: string;
  /** Index of the `@` itself. */
  start: number;
  /** Index just past the last character of the token — the caret. */
  end: number;
}

/**
 * Characters a mention may contain. Paths need `/`, `\`, `.`, `-` and `_`;
 * a symbol mention expands to `file:line`, which needs `:`. Space ends the
 * token, which is what makes "@src/api and then" stop at "src/api".
 */
const MENTION_BODY = /^[\w./\\:-]*$/;

export function mentionAt(text: string, caret: number): MentionToken | null {
  if (caret < 0 || caret > text.length) return null;

  // Walk back to the nearest `@`, giving up at whitespace. This bounds the
  // scan to the current word rather than the whole prompt on every keystroke;
  // correctness does not rest on it, because MENTION_BODY below rejects a query
  // containing a space anyway.
  let index = caret - 1;
  while (index >= 0) {
    const character = text[index];
    if (character === "@") break;
    if (/\s/.test(character)) return null;
    index -= 1;
  }
  if (index < 0) return null;

  // An `@` must open a word. Without this, "gowtham@example.com" offers
  // completions the moment the domain is typed, and every email address in a
  // prompt becomes a menu.
  const before = index > 0 ? text[index - 1] : "";
  if (before && !/\s/.test(before)) return null;

  const query = text.slice(index + 1, caret);
  if (!MENTION_BODY.test(query)) return null;
  return { query, start: index, end: caret };
}

/**
 * Replace a mention token with a chosen value, and report where the caret goes.
 *
 * A space follows it, the one already there or a new one, so the next keystroke
 * starts a new word rather than re-opening the menu on a mention that has
 * already been chosen.
 */
export function applyMention(
  text: string,
  token: MentionToken,
  value: string,
): { text: string; caret: number } {
  const inserted = `@${value} `;
  const after = text.slice(token.end);
  return {
    text: text.slice(0, token.start) + inserted + (after.startsWith(" ") ? after.slice(1) : after),
    caret: token.start + inserted.length,
  };
}

/**
 * The completed mentions in a prompt, in order, without duplicates: what the
 * composer shows as chips. A mention is complete once a space follows it, so
 * the one still being typed is not listed.
 */
export function completedMentions(text: string): string[] {
  const found: string[] = [];
  for (const match of text.matchAll(/(?:^|\s)@([\w./\\:-]+)(?=\s)/g)) {
    if (!found.includes(match[1])) found.push(match[1]);
  }
  return found;
}

/**
 * Remove every occurrence of one mention from the prompt, with the space after
 * it. Nothing else changes: tidying every double space as well flattened the
 * indentation of code pasted into the same prompt.
 */
export function removeMention(text: string, value: string): string {
  const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  return text.replace(new RegExp(`(^|\\s)@${escaped}(?=\\s|$) ?`, "g"), "$1");
}

export interface MentionCandidate {
  /** What is inserted into the prompt. */
  value: string;
  /** What is shown in the menu. */
  label: string;
  detail?: string;
  kind: "file" | "symbol";
}

/**
 * Rank file paths for a query: a basename match beats a match buried in a
 * directory name, and a shorter path beats a longer one at the same rank.
 *
 * Typing "client" should offer `src/api/client.ts` before
 * `src/api/generated/client-shims/index.ts`, which plain substring order does
 * not give.
 */
export function rankPaths(paths: string[], query: string, limit = 8): string[] {
  const needle = query.toLowerCase().replace(/\\/g, "/");
  if (!needle) return paths.slice(0, limit);
  const scored: { path: string; rank: number }[] = [];
  for (const path of paths) {
    const normalized = path.toLowerCase().replace(/\\/g, "/");
    const base = normalized.slice(normalized.lastIndexOf("/") + 1);
    let rank: number;
    if (base === needle) rank = 0;
    else if (base.startsWith(needle)) rank = 1;
    else if (normalized.startsWith(needle)) rank = 2;
    else if (base.includes(needle)) rank = 3;
    else if (normalized.includes(needle)) rank = 4;
    else continue;
    scored.push({ path, rank });
  }
  scored.sort(
    (a, b) => a.rank - b.rank || a.path.length - b.path.length || a.path.localeCompare(b.path),
  );
  return scored.slice(0, limit).map((item) => item.path);
}

interface TreeEntry {
  path: string;
  kind: "file" | "directory";
  children?: TreeEntry[];
}

/**
 * Flatten a workspace tree into relative file paths.
 *
 * Directories are descended but never offered: `@` inserts something the agent
 * will read, and `read_file` on a directory is an error, not a wider read.
 */
export function flattenTree(entries: TreeEntry[] | undefined, out: string[] = []): string[] {
  for (const entry of entries ?? []) {
    if (!entry || typeof entry.path !== "string") continue;
    if (entry.kind === "directory") flattenTree(entry.children, out);
    else out.push(entry.path);
  }
  return out;
}
