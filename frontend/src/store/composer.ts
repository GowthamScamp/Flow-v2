import { create } from "zustand";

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
 * it gets there: a new task's research idea writes the research draft, then
 * switches to it. In the current context this is `setDraft`.
 */
export function draftFor(context: string, text: string): void {
  const state = useComposer.getState();
  if (context === state.context) state.setDraft(text);
  else persistDraft(context, text);
}

const DEFAULT_CONTEXT = "draft:coding";

function storageKey(context: string): string {
  return `${DRAFT_PREFIX}${encodeURIComponent(context).slice(0, 240)}`;
}

function readDraft(context: string): string {
  try {
    return localStorage.getItem(storageKey(context)) ?? "";
  } catch {
    return "";
  }
}

function persistDraft(context: string, draft: string): void {
  try {
    if (draft) localStorage.setItem(storageKey(context), draft);
    else localStorage.removeItem(storageKey(context));
  } catch {
    // Storage can be unavailable (private mode, policy, or quota). The in-memory
    // draft remains authoritative for this window.
  }
}

interface ComposerState {
  context: string;
  draft: string;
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
  carryDraft: (from) => {
    if (from === get().context) return;
    const typed = readDraft(from);
    persistDraft(from, "");
    if (typed) get().setDraft(typed + get().draft);
  },
}));
