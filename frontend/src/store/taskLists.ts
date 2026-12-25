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
}

export const useTaskLists = create<TaskListsState>((set) => ({
  revision: 0,
  changed: () => set((state) => ({ revision: state.revision + 1 })),
}));
