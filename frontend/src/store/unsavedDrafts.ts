import { keepsHistory } from "../lib/keepsHistory";
import { useApp } from "./app";

/**
 * Text someone typed into an editor and has not saved: a workspace file, a
 * canvas, a research report.
 *
 * Each editor used to keep this in component state, and each lives in a side
 * panel tab that unmounts when another tab is chosen. Looking at the code graph
 * and coming back lost the edit with nothing said. It is kept here instead, and
 * in local storage under a key of its own, so closing the panel, switching tasks
 * or restarting Flow loses nothing either. A save or a discard removes it.
 *
 * With history switched off (Settings, Privacy) nothing is written to storage;
 * the draft then lasts as long as the window. The same goes for a file that
 * holds secrets, whose text is not copied out of it, and for a deleted task,
 * whose drafts stay only for an Undo. When there is more than storage should
 * hold, the drafts typed in longest ago stay out of it.
 */
export interface UnsavedDraft {
  text: string;
  /** What the text was edited from: a file's hash, or null where that is not tracked. */
  base: string | null;
  /** When it was last typed in (ms since epoch). */
  at: number;
  /** The task a canvas or report belongs to; its drafts go when it does. */
  task?: string;
}

const STORAGE_PREFIX = "flow:unsaved:";
/** Local storage holds about five million characters for the whole app. */
const MAX_STORED_CHARS = 1_000_000;
/** All drafts together leave room for the rest: messages, layout, choices. */
const MAX_TOTAL_CHARS = 3_000_000;
/** An edit nobody came back to for this long is dropped at the next start. */
const MAX_AGE_MS = 30 * 24 * 60 * 60 * 1_000;
/** Typing is stored once it pauses, not on every key. */
const STORE_DELAY_MS = 400;

const memory = new Map<string, UnsavedDraft>();
const changed = new Set<string>();
/** The drafts whose current text is in storage. */
const stored = new Set<string>();
/** Drafts that must not reach storage: they last as long as the window. */
const windowOnly = new Set<string>();
let loaded = false;
let timer: number | null = null;

function isDraft(value: unknown): value is UnsavedDraft {
  if (typeof value !== "object" || value === null) return false;
  const draft = value as Partial<UnsavedDraft>;
  return (
    typeof draft.text === "string" &&
    typeof draft.at === "number" &&
    (draft.base === null || typeof draft.base === "string")
  );
}

function load(): void {
  if (loaded) return;
  loaded = true;
  window.addEventListener("pagehide", flushDrafts);
  try {
    const keys: string[] = [];
    for (let index = 0; index < localStorage.length; index += 1) {
      const key = localStorage.key(index);
      if (key?.startsWith(STORAGE_PREFIX)) keys.push(key);
    }
    for (const key of keys) {
      let value: unknown = null;
      try {
        value = JSON.parse(localStorage.getItem(key) ?? "null");
      } catch {
        // Not something this wrote; removed below.
      }
      if (isDraft(value) && Date.now() - value.at < MAX_AGE_MS) {
        memory.set(key.slice(STORAGE_PREFIX.length), value);
        stored.add(key.slice(STORAGE_PREFIX.length));
      } else {
        localStorage.removeItem(key);
      }
    }
  } catch {
    // Storage is blocked: drafts last as long as the window.
  }
}

function mayStore(): boolean {
  return keepsHistory(useApp.getState().bootstrap);
}

/** The drafts to keep in storage, the one typed in last first. */
function wanted(): string[] {
  if (!mayStore()) return [];
  let room = MAX_TOTAL_CHARS;
  return [...memory]
    .filter(([key, draft]) => !windowOnly.has(key) && draft.text.length <= MAX_STORED_CHARS)
    .reverse()
    .sort(([, one], [, other]) => other.at - one.at)
    .filter(([, draft]) => (room -= draft.text.length) >= 0)
    .map(([key]) => key);
}

function unstore(key: string): void {
  try {
    localStorage.removeItem(STORAGE_PREFIX + key);
  } catch {
    // Storage is blocked: there is nothing in it to take out.
  }
  stored.delete(key);
}

/** Store one draft; those in `older` give way to it, the oldest first. */
function store(key: string, older: string[]): boolean {
  const value = JSON.stringify(memory.get(key));
  for (;;) {
    try {
      localStorage.setItem(STORAGE_PREFIX + key, value);
      stored.add(key);
      return true;
    } catch {
      let next = older.pop();
      while (next !== undefined && !stored.has(next)) next = older.pop();
      // Full of other things, or blocked: the copy in memory is still there.
      if (next === undefined) {
        stored.delete(key);
        return false;
      }
      unstore(next);
    }
  }
}

/** Write what changed to storage now, without waiting for typing to pause. */
export function flushDrafts(): void {
  if (timer !== null) window.clearTimeout(timer);
  timer = null;
  const keep = wanted();
  for (const key of new Set([...stored, ...changed])) {
    if (!keep.includes(key)) unstore(key);
  }
  for (const [index, key] of keep.entries()) {
    if (stored.has(key) && !changed.has(key)) continue;
    if (!store(key, keep.slice(index + 1))) break;
  }
  changed.clear();
}

function note(key: string): void {
  changed.add(key);
  timer ??= window.setTimeout(flushDrafts, STORE_DELAY_MS);
}

// Switching history off takes away what is already stored, not only what is
// typed from now on.
useApp.subscribe((state, previous) => {
  if (state.bootstrap === previous.bootstrap || mayStore()) return;
  load();
  for (const key of memory.keys()) changed.add(key);
  flushDrafts();
});

export function getDraft(key: string): UnsavedDraft | undefined {
  load();
  return memory.get(key);
}

export function setDraft(
  key: string,
  text: string,
  base: string | null = null,
  options: { task?: string; secret?: boolean } = {},
): void {
  load();
  const { task, secret = false } = options;
  if (secret) windowOnly.add(key);
  // Typed in again after an Undo of its task's delete: a draft like any other.
  else windowOnly.delete(key);
  memory.set(key, { text, base, at: Date.now(), ...(task ? { task } : {}) });
  note(key);
}

/** A task was deleted: nothing written in it stays in storage. */
export function forgetTaskDrafts(task: string): void {
  load();
  for (const [key, draft] of memory) {
    if (draft.task !== task) continue;
    windowOnly.add(key);
    changed.add(key);
  }
  flushDrafts();
}

export function clearDraft(key: string): void {
  load();
  if (memory.delete(key)) note(key);
}

/** Every draft whose key starts with `prefix`, with the rest of its key. */
export function draftsUnder(prefix: string): [string, UnsavedDraft][] {
  load();
  return [...memory]
    .filter(([key]) => key.startsWith(prefix))
    .map(([key, draft]) => [key.slice(prefix.length), draft]);
}

/** Forget the copy in memory and read storage again (tests: a new window). */
export function reloadDrafts(): void {
  if (timer !== null) window.clearTimeout(timer);
  timer = null;
  window.removeEventListener("pagehide", flushDrafts);
  memory.clear();
  stored.clear();
  changed.clear();
  windowOnly.clear();
  loaded = false;
}
