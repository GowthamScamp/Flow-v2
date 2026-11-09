import { create } from "zustand";
import { backend } from "../api/client";
import type { Bootstrap } from "../api/types";

/** Surfaces that share the single artifact panel on the right of the workbench. */
export type ArtifactTab =
  "plan" | "files" | "changes" | "graph" | "library" | "sources" | "report" | "canvas" | "output";

export const ARTIFACT_TABS: readonly ArtifactTab[] = [
  "plan",
  "files",
  "changes",
  "graph",
  "library",
  "sources",
  "report",
  "canvas",
  "output",
] as const;

interface AppState {
  bootstrap: Bootstrap | null;
  loading: boolean;
  error: string | null;
  artifactTab: ArtifactTab;
  artifactOpen: boolean;
  runtimeOpen: boolean;
  sidebarOpen: boolean;
  initialize: () => Promise<void>;
  refresh: () => Promise<void>;
  /**
   * Persist an appearance change made outside the Settings drawer.
   *
   * The sidebar theme toggle used to write only localStorage while App.tsx
   * re-applied the persisted `appearance.theme` on every bootstrap revision,
   * so flipping dark there was reverted on the next launch -- and immediately
   * if any setting was saved. Appearance has one home; this writes to it.
   */
  saveAppearance: (patch: Partial<Bootstrap["settings"]["appearance"]>) => Promise<void>;
  /** Selecting a tab also reveals the panel — choosing a surface implies showing it. */
  setArtifactTab: (tab: ArtifactTab) => void;
  toggleArtifact: () => void;
  setArtifactOpen: (open: boolean) => void;
  toggleRuntime: () => void;
  setRuntimeOpen: (open: boolean) => void;
  toggleSidebar: () => void;
  setSidebarOpen: (open: boolean) => void;
  /** The Ctrl+/ keyboard shortcut reference, openable from any screen. */
  shortcutsOpen: boolean;
  setShortcutsOpen: (open: boolean) => void;
  /** The canvas shown in the Canvas tab; null shows the newest. */
  canvasId: string | null;
  setCanvasId: (id: string | null) => void;
  /** A report asked for from the chat (its card's Open); the Report tab shows it. */
  reportId: string | null;
  openReport: (id: string | null) => void;
}

const uiKey = "flow:workbench-ui";

function isArtifactTab(value: unknown): value is ArtifactTab {
  return typeof value === "string" && (ARTIFACT_TABS as readonly string[]).includes(value);
}

function persisted(): Pick<
  AppState,
  "sidebarOpen" | "artifactOpen" | "artifactTab" | "runtimeOpen"
> {
  try {
    const value = JSON.parse(localStorage.getItem(uiKey) || "{}");
    return {
      sidebarOpen: value.sidebarOpen !== false,
      // Layouts written by the previous inspector/bottom-panel shell are read
      // leniently rather than discarded: an old `inspectorOpen` still means
      // "show the right-hand panel".
      artifactOpen: value.artifactOpen === true || value.inspectorOpen === true,
      artifactTab: isArtifactTab(value.artifactTab) ? value.artifactTab : "plan",
      runtimeOpen: value.runtimeOpen === true,
    };
  } catch {
    return {
      sidebarOpen: true,
      artifactOpen: false,
      artifactTab: "plan",
      runtimeOpen: false,
    };
  }
}

function remember(state: AppState): void {
  try {
    localStorage.setItem(
      uiKey,
      JSON.stringify({
        sidebarOpen: state.sidebarOpen,
        artifactOpen: state.artifactOpen,
        artifactTab: state.artifactTab,
        runtimeOpen: state.runtimeOpen,
      }),
    );
  } catch {
    // Layout persistence is optional; never break the live workbench when the
    // browser/desktop storage quota is unavailable.
  }
}

export const useApp = create<AppState>((set, get) => ({
  bootstrap: null,
  loading: true,
  error: null,
  ...persisted(),

  initialize: async () => {
    set({ loading: true, error: null });
    try {
      set({ bootstrap: await backend.bootstrap(), loading: false });
    } catch (error) {
      set({ error: error instanceof Error ? error.message : String(error), loading: false });
    }
  },
  refresh: async () => {
    try {
      set({ bootstrap: await backend.bootstrap(), error: null });
    } catch {
      // A background refresh failure must not unmount a healthy workbench. The
      // next explicit action or reconnect will retry using the last snapshot.
    }
  },
  saveAppearance: async (patch) => {
    const current = get().bootstrap;
    if (!current) return;
    const settings = {
      ...current.settings,
      appearance: { ...current.settings.appearance, ...patch },
    };
    // Paint immediately, then persist: the toggle must feel instant even if
    // the write is slow, and `adopt` on the next bootstrap is idempotent.
    set({ bootstrap: { ...current, settings } });
    try {
      const saved = await backend.saveSettings(settings);
      set((state) =>
        state.bootstrap ? { bootstrap: { ...state.bootstrap, settings: saved } } : state,
      );
    } catch {
      // Appearance is cosmetic and already applied locally; a failed write
      // must not tear down the workbench. The next save or reload reconciles.
    }
  },
  setArtifactTab: (artifactTab) => {
    set({ artifactTab, artifactOpen: true });
    remember(get());
  },
  toggleArtifact: () => {
    set((state) => ({ artifactOpen: !state.artifactOpen }));
    remember(get());
  },
  setArtifactOpen: (artifactOpen) => {
    set({ artifactOpen });
    remember(get());
  },
  toggleRuntime: () => {
    set((state) => ({ runtimeOpen: !state.runtimeOpen }));
    remember(get());
  },
  setRuntimeOpen: (runtimeOpen) => {
    set({ runtimeOpen });
    remember(get());
  },
  toggleSidebar: () => {
    set((state) => ({ sidebarOpen: !state.sidebarOpen }));
    remember(get());
  },
  setSidebarOpen: (sidebarOpen) => {
    set({ sidebarOpen });
    remember(get());
  },
  shortcutsOpen: false,
  setShortcutsOpen: (shortcutsOpen) => set({ shortcutsOpen }),
  canvasId: null,
  setCanvasId: (canvasId) => set({ canvasId }),
  reportId: null,
  openReport: (reportId) => {
    if (reportId === null) {
      set({ reportId });
      return;
    }
    set({ reportId, artifactTab: "report", artifactOpen: true });
    remember(get());
  },
}));
