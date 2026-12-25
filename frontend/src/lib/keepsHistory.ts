import type { Bootstrap } from "../api/types";

/** Whether history is kept (Settings, Privacy): with it off, nothing typed is stored. */
export function keepsHistory(bootstrap: Bootstrap | null): boolean {
  return bootstrap?.settings.privacy?.retain_history !== false;
}
