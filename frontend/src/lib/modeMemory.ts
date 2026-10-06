/**
 * What each mode was showing when the user left it.
 *
 * Switching Chat → Code → Chat must land back on the same conversation at the
 * same scroll position (spec: "switching modes preserves each mode's state").
 * Runs keep going on the backend regardless; this only remembers where the user
 * was. Everything here is a convenience: storage may be unavailable, and every
 * reader falls back to the mode's home.
 */

export type AppMode = "chat" | "coding" | "research";

const SESSIONS_KEY = "friday:mode-sessions";
const SCROLL_KEY = "friday:scroll-positions";
const MAX_SCROLL_ENTRIES = 60;

/** Scroll positions not yet written to storage, keyed by session. */
const pendingScroll = new Map<string, ScrollMemory>();
let flushHandle: number | null = null;

export interface ScrollMemory {
  top: number;
  /** True when the user was following the latest output. */
  atBottom: boolean;
}

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Quota or privacy mode: the feature degrades to "open the mode home".
  }
}

export function isAppMode(value: string | null | undefined): value is AppMode {
  return value === "chat" || value === "coding" || value === "research";
}

export function rememberModeSession(mode: AppMode, sessionId: string): void {
  const sessions = read<Partial<Record<AppMode, string>>>(SESSIONS_KEY, {});
  if (sessions[mode] === sessionId) return;
  write(SESSIONS_KEY, { ...sessions, [mode]: sessionId });
}

export function lastModeSession(mode: AppMode): string | null {
  const value = read<Partial<Record<AppMode, string>>>(SESSIONS_KEY, {})[mode];
  return typeof value === "string" && value ? value : null;
}

/** Drop a deleted conversation everywhere it is remembered. */
export function forgetSession(sessionId: string): void {
  const sessions = read<Partial<Record<AppMode, string>>>(SESSIONS_KEY, {});
  let changed = false;
  for (const mode of Object.keys(sessions) as AppMode[]) {
    if (sessions[mode] === sessionId) {
      delete sessions[mode];
      changed = true;
    }
  }
  if (changed) write(SESSIONS_KEY, sessions);
  pendingScroll.delete(sessionId);
  const scroll = read<Record<string, ScrollMemory>>(SCROLL_KEY, {});
  if (sessionId in scroll) {
    delete scroll[sessionId];
    write(SCROLL_KEY, scroll);
  }
}

/** Where switching to a mode should go: its last conversation, else its home. */
export function modeRoute(mode: AppMode): string {
  const last = lastModeSession(mode);
  return last ? `/${mode}/${last}` : `/${mode}`;
}

export function modeFromPath(pathname: string): AppMode | null {
  const first = pathname.split("/")[1] ?? "";
  return isAppMode(first) ? first : null;
}

/** Called on every scroll event; written to storage at most once per second. */
export function rememberScroll(sessionId: string, memory: ScrollMemory): void {
  pendingScroll.set(sessionId, memory);
  if (flushHandle !== null) return;
  flushHandle = window.setTimeout(flushScroll, 1_000);
}

export function flushScroll(): void {
  if (flushHandle !== null) {
    window.clearTimeout(flushHandle);
    flushHandle = null;
  }
  if (!pendingScroll.size) return;
  const stored = read<Record<string, ScrollMemory>>(SCROLL_KEY, {});
  for (const [id, memory] of pendingScroll) {
    delete stored[id];
    stored[id] = memory;
  }
  pendingScroll.clear();
  const entries = Object.entries(stored);
  write(SCROLL_KEY, Object.fromEntries(entries.slice(-MAX_SCROLL_ENTRIES)));
}

export function savedScroll(sessionId: string): ScrollMemory | null {
  const pending = pendingScroll.get(sessionId);
  if (pending) return pending;
  const value = read<Record<string, ScrollMemory>>(SCROLL_KEY, {})[sessionId];
  return value && typeof value.top === "number" ? value : null;
}
