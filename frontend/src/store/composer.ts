import { create } from "zustand";
import { keepsHistory } from "../lib/keepsHistory";
import type { AttachmentInfo } from "../ws/events";
import { useApp } from "./app";

const DRAFT_PREFIX = "flow:prompt-draft:";

/** Asks the composer to take focus (another surface just filled its draft). */
export const FOCUS_COMPOSER_EVENT = "flow:focus-composer";

/** Put ``text`` in the composer, unsent, and move focus there. */
export function composeDraft(text: string): void {
  useComposer.getState().setDraft(text);
  window.dispatchEvent(new CustomEvent(FOCUS_COMPOSER_EVENT));
}
/**
 * Put ``text`` in the draft of another context, for the composer to find when
 * it gets there. In the current context this is `setDraft`.
 */
export function draftFor(context: string, text: string): void {
  const state = useComposer.getState();
  if (context === state.context) state.setDraft(text);
  else persistDraft(context, text);
}

/**
 * Put ``text`` in another box ahead of what that box already holds, which its
 * owner typed and never sent.
 */
export function addToDraft(context: string, text: string): void {
  const older = readDraft(context);
  if (older === text || older.startsWith(`${text}\n`)) return;
  draftFor(context, older.trim() ? `${text}\n\n${older}` : text);
}

const DEFAULT_CONTEXT = "draft:coding";

function storageKey(context: string): string {
  // Cut before it is encoded: half an escape could not be read back.
  return `${DRAFT_PREFIX}${encodeURIComponent(context.slice(0, 80))}`;
}

/**
 * Drafts for this window only: storage did not take them (it is full, or
 * blocked), or history is off (Settings, Privacy) and nothing typed is stored.
 */
const unstored = new Map<string, string>();

function readDraft(context: string): string {
  const held = unstored.get(context);
  if (held !== undefined) return held;
  try {
    return localStorage.getItem(storageKey(context)) ?? "";
  } catch {
    return "";
  }
}

function mayStore(): boolean {
  return keepsHistory(useApp.getState().bootstrap);
}

function persistDraft(context: string, draft: string): void {
  try {
    if (draft && !mayStore()) {
      localStorage.removeItem(storageKey(context));
      unstored.set(context, draft);
      return;
    }
    if (draft) localStorage.setItem(storageKey(context), draft);
    else localStorage.removeItem(storageKey(context));
    unstored.delete(context);
  } catch {
    // Storage can be unavailable (private mode, policy, or quota). The draft is
    // kept here instead, so going to another task and back does not lose it.
    unstored.set(context, draft);
  }
}

// Switching history off takes away what is already stored, and leaves it in the box.
useApp.subscribe((state, previous) => {
  if (state.bootstrap === previous.bootstrap || mayStore()) return;
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(DRAFT_PREFIX)) continue;
      const draft = localStorage.getItem(key);
      const context = decodeURIComponent(key.slice(DRAFT_PREFIX.length));
      if (draft && !unstored.has(context)) unstored.set(context, draft);
      localStorage.removeItem(key);
    }
  } catch {
    // Storage is blocked: there is nothing in it to take out.
  }
});

/** What was typed and attached in a task's box and never sent. */
export interface UnsentDraft {
  text: string;
  files: readonly AttachmentInfo[];
}

/**
 * Take a deleted task's unsent text and files away, off this computer too, and
 * hand them over for an Undo to put back.
 */
export function takeUnsent(sessionId: string): UnsentDraft {
  const context = `session:${sessionId}`;
  const { setAside, files, clearDraft, setFiles } = useComposer.getState();
  // An edit of an earlier message was in the box, over what was typed before.
  const aside = setAside?.context === context ? setAside : null;
  const unsent = {
    text: aside?.text ?? readDraft(context),
    files: aside?.files ?? files[context] ?? NO_FILES,
  };
  if (aside) useComposer.setState({ setAside: null });
  clearDraft(context);
  setFiles(context, []);
  return unsent;
}

/** An Undo brought the task back: its box is as it was. */
export function restoreUnsent(sessionId: string, unsent: UnsentDraft): void {
  const context = `session:${sessionId}`;
  if (unsent.text) addToDraft(context, unsent.text);
  if (unsent.files.length) {
    useComposer.getState().setFiles(context, (files) => [...unsent.files, ...files]);
  }
}

/** The box as it was before an edit of an earlier message took it over. */
export interface SetAside {
  /** The task, and the message being edited in it. */
  context: string;
  seq: number;
  text: string;
  files: readonly AttachmentInfo[];
}

/** No files, shared so selectors return a stable value. */
export const NO_FILES: readonly AttachmentInfo[] = Object.freeze([]);

interface ComposerState {
  context: string;
  draft: string;
  /**
   * Files attached and not sent yet, by the task they were attached in: they
   * are still there after a look at another task, and never land in it. Kept
   * for this window only; the server holds each one for its own task.
   */
  files: Record<string, readonly AttachmentInfo[]>;
  setFiles: (
    context: string,
    next:
      readonly AttachmentInfo[] | ((files: readonly AttachmentInfo[]) => readonly AttachmentInfo[]),
  ) => void;
  /** Kept here, not in the box, which is gone while a project page is open. */
  setAside: SetAside | null;
  setContext: (context: string) => void;
  setDraft: (draft: string) => void;
  /**
   * Clear a draft — the current one, or the one a prompt was typed into.
   *
   * A first prompt creates its session while it is being sent, which moves the
   * composer from the `draft:<mode>` context to `session:<id>`. Clearing only
   * the current context then left the sent prompt stored under the draft key,
   * and it reappeared in the next new conversation.
   */
  clearDraft: (context?: string) => void;
  /**
   * Move what was typed under ``from`` into the current, new context, ahead
   * of anything typed here since the switch.
   *
   * Attaching a file creates the conversation, which switches contexts while
   * the user may still be typing. A copy taken before that switch is stale:
   * written back afterwards, it erased everything typed in the meantime. The
   * stored draft is current to the last keystroke.
   */
  carryDraft: (from: string) => void;
}

/**
 * The prompt draft, lifted out of the composer so the empty-state suggestions
 * can fill it. Suggestions populate the box rather than sending, so the prompt
 * can be edited before it runs.
 *
 * The draft survives reloads and disconnects — losing typed input because a
 * socket dropped is not acceptable.
 */
export const useComposer = create<ComposerState>((set, get) => ({
  context: DEFAULT_CONTEXT,
  draft: readDraft(DEFAULT_CONTEXT),
  setContext: (context) => {
    if (!context || context === get().context) return;
    set({ context, draft: readDraft(context) });
  },
  setDraft: (draft) => {
    set({ draft });
    persistDraft(get().context, draft);
  },
  clearDraft: (context) => {
    const target = context ?? get().context;
    persistDraft(target, "");
    if (target === get().context) set({ draft: "" });
  },
  files: {},
  setAside: null,
  setFiles: (context, next) =>
    set((state) => {
      const value = typeof next === "function" ? next(state.files[context] ?? NO_FILES) : next;
      const files = { ...state.files };
      if (value.length) files[context] = value;
      else delete files[context];
      return { files };
    }),
  carryDraft: (from) => {
    if (from === get().context) return;
    const typed = readDraft(from);
    persistDraft(from, "");
    if (typed) get().setDraft(typed + get().draft);
  },
}));
