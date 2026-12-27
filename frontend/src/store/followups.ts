import { create } from "zustand";
import { keepsHistory } from "../lib/keepsHistory";
import { useApp } from "./app";

/**
 * Messages queued to run after the current task, per conversation (3.0,
 * ADR-062). Alt+Enter while the agent works puts a message here, and so does a
 * message that reached the agent too late to steer it. Each one is sent as its
 * own prompt when the task before it completes; after a Stop or a failure the
 * queue pauses until the user sends the next one.
 *
 * The queue lives in the window, beside the draft: it can be edited and
 * cleared, and it survives a reload, while a run's lifecycle on the server
 * stays one prompt, one run. With history off (Settings, Privacy) it is not
 * stored, and lasts as long as the window.
 */
export interface QueuedMessage {
  id: string;
  text: string;
}

const PREFIX = "flow:followups:";
/** Kept small: a queue is a few next steps, not a backlog. */
export const MAX_QUEUED = 10;

function storageKey(sessionId: string): string {
  return `${PREFIX}${encodeURIComponent(sessionId).slice(0, 200)}`;
}

function read(sessionId: string): QueuedMessage[] {
  try {
    const raw = localStorage.getItem(storageKey(sessionId));
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter(
        (item): item is QueuedMessage =>
          typeof item === "object" &&
          item !== null &&
          typeof (item as QueuedMessage).id === "string" &&
          typeof (item as QueuedMessage).text === "string",
      )
      .slice(0, MAX_QUEUED);
  } catch {
    return [];
  }
}

function mayStore(): boolean {
  return keepsHistory(useApp.getState().bootstrap);
}

function persist(sessionId: string, queue: QueuedMessage[]): void {
  try {
    if (queue.length && mayStore())
      localStorage.setItem(storageKey(sessionId), JSON.stringify(queue));
    else localStorage.removeItem(storageKey(sessionId));
  } catch {
    // Storage can be unavailable (private mode, policy, or quota); the queue
    // in memory still holds for this window.
  }
}

let counter = 0;
function nextId(): string {
  counter += 1;
  return `q${Date.now().toString(36)}${counter}`;
}

interface FollowupState {
  /** Loaded queues by conversation; read with ``hydrate`` first. */
  queues: Record<string, QueuedMessage[]>;
  /** Conversations whose queue waits for the user (after Stop or a failure). */
  paused: Record<string, boolean>;
  /** Load a conversation's stored queue (once); returns it. */
  hydrate: (sessionId: string) => QueuedMessage[];
  /** Add to the end of the queue; false when it is full or the text empty. */
  enqueue: (sessionId: string, text: string) => boolean;
  remove: (sessionId: string, id: string) => void;
  /** Take the first message off the queue, or null when it is empty. */
  takeNext: (sessionId: string) => QueuedMessage | null;
  /** Put a message that could not be sent back at the front. */
  putBack: (sessionId: string, item: QueuedMessage) => void;
  setPaused: (sessionId: string, paused: boolean) => void;
  clear: (sessionId: string) => void;
}

/** The empty queue, shared so selectors return a stable value. */
export const NO_QUEUE: readonly QueuedMessage[] = Object.freeze([]);

export const useFollowups = create<FollowupState>((set, get) => {
  function load(sessionId: string): QueuedMessage[] {
    const known = get().queues[sessionId];
    if (known) return known;
    const stored = read(sessionId);
    set((state) => ({ queues: { ...state.queues, [sessionId]: stored } }));
    return stored;
  }

  function store(sessionId: string, queue: QueuedMessage[]): void {
    set((state) => ({ queues: { ...state.queues, [sessionId]: queue } }));
    persist(sessionId, queue);
  }

  return {
    queues: {},
    paused: {},
    hydrate: load,
    enqueue: (sessionId, text) => {
      const trimmed = text.trim();
      const queue = load(sessionId);
      if (!trimmed || queue.length >= MAX_QUEUED) return false;
      store(sessionId, [...queue, { id: nextId(), text: trimmed }]);
      return true;
    },
    remove: (sessionId, id) => {
      const queue = load(sessionId).filter((item) => item.id !== id);
      store(sessionId, queue);
      if (!queue.length) get().setPaused(sessionId, false);
    },
    takeNext: (sessionId) => {
      const [first, ...rest] = load(sessionId);
      if (!first) return null;
      store(sessionId, rest);
      return first;
    },
    putBack: (sessionId, item) => store(sessionId, [item, ...load(sessionId)]),
    setPaused: (sessionId, paused) =>
      set((state) => ({ paused: { ...state.paused, [sessionId]: paused } })),
    clear: (sessionId) => {
      store(sessionId, []);
      get().setPaused(sessionId, false);
    },
  };
});

// Switching history off takes away what is already stored; the queues stay here.
useApp.subscribe((state, previous) => {
  if (state.bootstrap === previous.bootstrap || mayStore()) return;
  try {
    for (const key of Object.keys(localStorage)) {
      if (!key.startsWith(PREFIX)) continue;
      const sessionId = decodeURIComponent(key.slice(PREFIX.length));
      useFollowups.getState().hydrate(sessionId);
      localStorage.removeItem(key);
    }
  } catch {
    // Storage is blocked: there is nothing in it to take out.
  }
});
