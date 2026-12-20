/**
 * The two modes, and what each was showing when the user left it.
 *
 * Flow 3.0 has two modes: **Work**, the general agent (chat, folders, Office,
 * research, apps), and **Code**. An item in Work is a task; one that researches
 * is still a Work task, so research is something Work does, not a mode.
 *
 * Switching Work → Code → Work must land back on the same task at the same
 * scroll position (spec: "switching modes preserves each mode's state"). Runs
 * keep going on the backend regardless; this only remembers where the user
 * was. Everything here is a convenience: storage may be unavailable, and every
 * reader falls back to a new item in that mode.
 */

export type AppMode = "work" | "coding";

/** What a new item starts as: a Work task, a Work task that researches, or Code. */
export type StartKind = AppMode | "research";

/** What a mode calls starting one of its items: a task in Work, a session in Code. */
export const NEW_ITEM_LABEL: Record<AppMode, string> = {
  work: "New task",
  coding: "New session",
};

/** What a mode calls one of its items, and several: tasks in Work, sessions in Code. */
export const ITEM_NOUN: Record<AppMode, { one: string; many: string }> = {
  work: { one: "task", many: "tasks" },
  coding: { one: "session", many: "sessions" },
};

/** Asks the open workbench to start a new item (the /clear and Research path). */
const NEW_ITEM_EVENT = "flow:new-conversation";

/**
 * Start a new item from somewhere that cannot navigate (the composer): the
 * workbench starts it in the project on screen. With no `kind`, the item is
 * of the mode on screen.
 */
export function requestNewItem(kind?: StartKind): void {
  window.dispatchEvent(new CustomEvent(NEW_ITEM_EVENT, { detail: { kind } }));
}

/** Listen for `requestNewItem`; returns the function that stops listening. */
export function onNewItemRequest(handler: (kind: StartKind | undefined) => void): () => void {
  const listener = (event: Event) => {
    const kind = (event as CustomEvent<{ kind?: unknown } | null>).detail?.kind;
    handler(kind === "work" || kind === "coding" || kind === "research" ? kind : undefined);
  };
  window.addEventListener(NEW_ITEM_EVENT, listener);
  return () => window.removeEventListener(NEW_ITEM_EVENT, listener);
}

/** Route segments 2.x used for what is now Work; they redirect to `/work`. */
const LEGACY_WORK_SEGMENTS = new Set(["chat", "research"]);

const SESSIONS_KEY = "flow:mode-sessions";
const SCROLL_KEY = "flow:scroll-positions";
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
    // Quota or privacy mode: the feature degrades to "open a new item".
  }
}

export function isAppMode(value: string | null | undefined): value is AppMode {
  return value === "work" || value === "coding";
}

/**
 * The mode a stored conversation belongs to.
 *
 * The server keeps the name a conversation was created with, so rows from 2.x
 * say `chat` or `research`: both are Work now. Anything else that is not Code
 * (`skeleton`, an unknown value) went to Code before 3.0 and still does.
 */
export function appModeOf(mode: string | null | undefined): AppMode {
  return mode === "work" || (mode && LEGACY_WORK_SEGMENTS.has(mode)) ? "work" : "coding";
}

/** The route that opens a stored conversation, in the mode it belongs to. */
export function sessionRoute(mode: string | null | undefined, sessionId: string): string {
  return `/${appModeOf(mode)}/${sessionId}`;
}

/**
 * The route for a new, unsent item: `/work/new`, `/coding/new`, or a Work task
 * that researches (`/work/new?research=1`). `projectId` makes it join a project.
 */
export function draftRoute(kind: StartKind, projectId?: string | null): string {
  const mode: AppMode = kind === "coding" ? "coding" : "work";
  const query = new URLSearchParams();
  if (kind === "research") query.set("research", "1");
  if (projectId) query.set("in", projectId);
  const suffix = query.toString();
  return `/${mode}/new${suffix ? `?${suffix}` : ""}`;
}

/**
 * Where a 2.x route now lives, or null when the route is current.
 *
 * `/chat/:id` and `/research/:id` become `/work/:id`; their homes become
 * `/work`. A new research task keeps asking for research
 * (`/research/new` → `/work/new?research=1`). The query string is kept, so an
 * open Settings section or a project (`?in=`) survives the redirect.
 */
export function legacyModeRedirect(pathname: string, search = ""): string | null {
  const parts = pathname.split("/");
  const first = parts[1] ?? "";
  if (!LEGACY_WORK_SEGMENTS.has(first)) return null;
  const rest = parts.slice(2).join("/");
  const query = new URLSearchParams(search);
  if (first === "research" && rest === "new") query.set("research", "1");
  const suffix = query.toString();
  return `/work${rest ? `/${rest}` : ""}${suffix ? `?${suffix}` : ""}`;
}

type RememberedSessions = Partial<Record<AppMode | "chat" | "research", string>>;

export function rememberModeSession(mode: AppMode, sessionId: string): void {
  const sessions = read<RememberedSessions>(SESSIONS_KEY, {});
  if (sessions[mode] === sessionId) return;
  write(SESSIONS_KEY, { ...sessions, [mode]: sessionId });
}

export function lastModeSession(mode: AppMode): string | null {
  const sessions = read<RememberedSessions>(SESSIONS_KEY, {});
  // Remembered by 2.x under Chat or Research: either was Work's last task.
  const value =
    sessions[mode] ?? (mode === "work" ? (sessions.chat ?? sessions.research) : undefined);
  return typeof value === "string" && value ? value : null;
}

/** Drop a deleted conversation everywhere it is remembered. */
export function forgetSession(sessionId: string): void {
  const sessions = read<RememberedSessions>(SESSIONS_KEY, {});
  let changed = false;
  for (const mode of Object.keys(sessions) as (keyof RememberedSessions)[]) {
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

/** Where switching to a mode should go: its last item, else a new one. */
export function modeRoute(mode: AppMode): string {
  const last = lastModeSession(mode);
  return last ? `/${mode}/${last}` : `/${mode}/new`;
}

/**
 * Where a route without an item now goes, or null when the route names one.
 *
 * There is no opening page and no mode home: Flow opens on a new task, the
 * way a conversation app opens on its message box. `/` and `/work` become
 * `/work/new`, `/coding` becomes `/coding/new`, and `/audit` opens the
 * activity log over a new task. The query string is kept, so `?settings=` and
 * `?in=<project>` survive the redirect.
 */
export function homeRedirect(pathname: string, search = ""): string | null {
  const path = pathname.replace(/\/+$/, "") || "/";
  const target =
    path === "/" || path === "/work" || path === "/audit"
      ? "/work/new"
      : path === "/coding"
        ? "/coding/new"
        : null;
  if (!target) return null;
  const query = new URLSearchParams(search);
  if (path === "/audit") query.set("settings", "audit");
  const suffix = query.toString();
  return `${target}${suffix ? `?${suffix}` : ""}`;
}

/** The mode a route shows; a 2.x route names Work while it redirects. */
export function modeFromPath(pathname: string): AppMode | null {
  const first = pathname.split("/")[1] ?? "";
  if (LEGACY_WORK_SEGMENTS.has(first)) return "work";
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
