/**
 * Renderer preference keys carry the product name, so each rebrand leaves a
 * generation of entries behind:
 *
 *   code-chat:*  ->  orion:*  ->  friday:*  ->  flow:*
 *
 * The older hops are applied first, into the `friday:` generation they were
 * written for, and then everything in that generation is carried to `flow:`.
 * So a profile that skipped one or more releases still upgrades. Order is
 * newest-generation-first and load-bearing: a copy only writes when the
 * destination is empty, so whichever source is listed first wins, and a
 * profile carrying several generations keeps the newest value.
 */
const migrations: ReadonlyArray<readonly [string, string]> = [
  // orion -> friday.
  ["orion:theme", "friday:theme"],
  ["orion:theme-family", "friday:theme-family"],
  ["orion:workbench-ui", "friday:workbench-ui"],
  ["orion:last-session", "friday:last-session"],
  ["orion:bottom-height", "friday:bottom-height"],
  ["orion:prompt-draft:global", "friday:prompt-draft:draft%3Acoding"],
  ["friday:prompt-draft:global", "friday:prompt-draft:draft%3Acoding"],
  // code-chat -> friday (installs that never ran the Orion-named build).
  ["code-chat:theme", "friday:theme"],
  ["code-chat:workbench-ui", "friday:workbench-ui"],
  ["code-chat:last-session", "friday:last-session"],
  ["code-chat:prompt-draft", "friday:prompt-draft:draft%3Acoding"],
  ["code-chat:bottom-height", "friday:bottom-height"],
];

/** Keys outside the `name:` scheme, renamed one by one. */
const renamedKeys: ReadonlyArray<readonly [string, string]> = [
  ["friday.research.options", "flow.research.options"],
];

/** Stored values that named the old product. */
function renamedValue(key: string, value: string): string {
  // The default theme family was called "friday".
  return key === "flow:theme-family" && value === "friday" ? "flow" : value;
}

function copyPrefix(from: string, to: string): void {
  // Collect first: setItem during iteration shifts localStorage's indexes.
  const keys: string[] = [];
  for (let index = 0; index < localStorage.length; index += 1) {
    const key = localStorage.key(index);
    if (key?.startsWith(from)) keys.push(key);
  }
  for (const key of keys) {
    const target = `${to}${key.slice(from.length)}`;
    if (localStorage.getItem(target) !== null) continue;
    const value = localStorage.getItem(key);
    if (value !== null) localStorage.setItem(target, renamedValue(target, value));
  }
}

/**
 * Copy legacy renderer preferences once without deleting the originals.
 *
 * Keeping the old entries makes rollback safe. Durable conversations, provider
 * profiles, and secrets live outside localStorage and keep their storage
 * identities across renames.
 */
export function migrateLegacyStorage(): void {
  try {
    for (const [legacy, current] of migrations) {
      if (localStorage.getItem(current) !== null) continue;
      const value = localStorage.getItem(legacy);
      if (value !== null) localStorage.setItem(current, value);
    }
    // Per-session composer drafts are keyed by session id, so they cannot be
    // enumerated one by one: copy the whole prefix.
    copyPrefix("orion:prompt-draft:", "friday:prompt-draft:");
    copyPrefix("friday:", "flow:");
    for (const [legacy, current] of renamedKeys) {
      if (localStorage.getItem(current) !== null) continue;
      const value = localStorage.getItem(legacy);
      if (value !== null) localStorage.setItem(current, value);
    }
    localStorage.setItem("flow:storage-schema", "3");
  } catch {
    // Storage may be unavailable in hardened/private browser contexts. Flow
    // still functions; only renderer preferences cease to persist.
  }
}
