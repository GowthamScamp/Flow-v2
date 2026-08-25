/**
 * Renderer preference keys carry the product name, so each rebrand leaves a
 * generation of entries behind:
 *
 *   code-chat:*  ->  orion:*  ->  friday:*
 *
 * Both hops are listed so a profile that skipped the middle release still
 * upgrades. Order is newest-generation-first and load-bearing: the copy below
 * only writes when the destination is empty, so whichever source is listed
 * first wins. A profile carrying both generations should keep the newer value.
 */
const migrations: ReadonlyArray<readonly [string, string]> = [
  // orion -> friday (the immediately preceding release).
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

/**
 * Copy legacy renderer preferences once without deleting the originals.
 *
 * Keeping the old entries makes rollback safe. Durable conversations, provider
 * profiles, and secrets live outside localStorage and are migrated separately.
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
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (!key || !key.startsWith("orion:prompt-draft:")) continue;
      const target = `friday:${key.slice("orion:".length)}`;
      if (localStorage.getItem(target) === null) {
        const value = localStorage.getItem(key);
        if (value !== null) localStorage.setItem(target, value);
      }
    }
    localStorage.setItem("friday:storage-schema", "2");
  } catch {
    // Storage may be unavailable in hardened/private browser contexts. open Friday
    // still functions; only renderer preferences cease to persist.
  }
}
