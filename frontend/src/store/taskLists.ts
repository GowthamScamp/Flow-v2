import { create } from "zustand";

/**
 * Tasks are listed in more than one place (Recents, All tasks), and each list
 * holds rows of its own. A delete or an Undo in one of them left the other as
 * it was: the task that came back could not be found, and one that was gone
 * still opened.
 */
interface TaskListsState {
  /** Bumped when a task was deleted, brought back, renamed or pinned. */
  revision: number;
  changed: () => void;
  /** When a delete was last asked for, in every list together. */
  lastDeleteAt: number | null;
  /** Whether this delete is one of its own, not the last one pressed twice. */
  claimDelete: (withinMs: number) => boolean;
}

export const useTaskLists = create<TaskListsState>((set, get) => ({
  revision: 0,
  changed: () => set((state) => ({ revision: state.revision + 1 })),
  lastDeleteAt: null,
  claimDelete: (withinMs) => {
    const now = performance.now();
    const last = get().lastDeleteAt;
    if (last !== null && now - last < withinMs) return false;
    set({ lastDeleteAt: now });
    return true;
  },
}));
