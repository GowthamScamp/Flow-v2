const migrations: ReadonlyArray<readonly [string, string]> = [
  ["code-chat:theme", "orion:theme"],
  ["code-chat:workbench-ui", "orion:workbench-ui"],
  ["code-chat:last-session", "orion:last-session"],
  ["code-chat:prompt-draft", "orion:prompt-draft:draft%3Acoding"],
  ["orion:prompt-draft:global", "orion:prompt-draft:draft%3Acoding"],
  ["code-chat:bottom-height", "orion:bottom-height"],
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
    localStorage.setItem("orion:storage-schema", "1");
  } catch {
    // Storage may be unavailable in hardened/private browser contexts. Orion
    // still functions; only renderer preferences cease to persist.
  }
}
