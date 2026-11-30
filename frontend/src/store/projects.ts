import { create } from "zustand";
import { backend } from "../api/client";
import type { ProjectOrigin, ProjectSummary } from "../api/types";
import type { AppMode } from "../lib/modeMemory";

/**
 * Projects, shared by Work and Code (the owner's review, 2026-10-30). The
 * sidebar lists them in both modes; each remembers the mode it was made in.
 * A conversation in a project lives only there.
 */
interface ProjectsState {
  /** Null until the first load. */
  projects: ProjectSummary[] | null;
  error: string;
  /** Bumped whenever a conversation joins or leaves a project, so the lists
   * that show conversations reload. */
  revision: number;
  /**
   * The project a conversation started from the new-conversation screen
   * joins when its first message creates it (`?in=<id>` on that route).
   */
  draftProjectId: string | null;
  load: () => Promise<void>;
  create: (name: string, origin: ProjectOrigin) => Promise<ProjectSummary | null>;
  /** A conversation moved, a project was renamed or deleted: reload. */
  changed: () => Promise<void>;
  setDraftProject: (id: string | null) => void;
}

function message(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

export const useProjects = create<ProjectsState>((set, get) => ({
  projects: null,
  error: "",
  revision: 0,
  draftProjectId: null,
  load: async () => {
    try {
      set({ projects: await backend.projects(), error: "" });
    } catch (cause) {
      set((state) => ({ projects: state.projects ?? [], error: message(cause) }));
    }
  },
  create: async (name, origin) => {
    const trimmed = name.trim();
    if (!trimmed) return null;
    try {
      const project = await backend.createProject({ name: trimmed, origin_mode: origin });
      await get().load();
      return project;
    } catch (cause) {
      set({ error: message(cause) });
      return null;
    }
  },
  changed: async () => {
    set((state) => ({ revision: state.revision + 1 }));
    await get().load();
  },
  setDraftProject: (id) => {
    if (get().draftProjectId !== id) set({ draftProjectId: id });
  },
}));

/** What the sidebar's search keeps: name or instructions contain every word. */
export function matchesProject(project: ProjectSummary, query: string): boolean {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const text = `${project.name} ${project.instructions}`.toLowerCase();
  return words.every((word) => text.includes(word));
}

/** A mode's name where a project says which it was made in. */
export const PROJECT_MODE_LABEL: Record<AppMode, string> = {
  work: "Work",
  coding: "Code",
};
