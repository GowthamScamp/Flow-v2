import { create } from "zustand";
import { backend } from "../api/client";
import type { ModelRuntimeStatus } from "../api/types";

/**
 * Where the selected model is (ADR-036): running, loading, in memory, or not.
 *
 * One store for the top bar's chip and anything else that asks, so a Load in
 * the popover and a turn loading the model show the same state.
 */
interface ModelRuntimeState {
  providerId: string | null;
  status: ModelRuntimeStatus | null;
  /** A Load or Unload the user asked for, until the backend answers. */
  pending: "load" | "unload" | null;
  error: string | null;
  track: (providerId: string | null) => void;
  refresh: () => Promise<void>;
  load: () => Promise<void>;
  unload: () => Promise<void>;
}

function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export const useModelRuntime = create<ModelRuntimeState>((set, get) => ({
  providerId: null,
  status: null,
  pending: null,
  error: null,

  track: (providerId) => {
    if (get().providerId === providerId) return;
    set({ providerId, status: null, pending: null, error: null });
    void get().refresh();
  },

  refresh: async () => {
    const id = get().providerId;
    if (!id) return;
    try {
      const status = await backend.providerRuntime(id);
      if (get().providerId === id) set({ status, error: null });
    } catch (error) {
      if (get().providerId === id) set({ error: messageOf(error) });
    }
  },

  load: async () => {
    const id = get().providerId;
    if (!id || get().pending) return;
    set({ pending: "load", error: null });
    try {
      // The poll shows "starting" and "loading" while this request runs.
      const status = await backend.loadModel(id);
      if (get().providerId === id) set({ status });
    } catch (error) {
      if (get().providerId === id) set({ error: messageOf(error) });
    } finally {
      if (get().providerId === id) set({ pending: null });
    }
  },

  unload: async () => {
    const id = get().providerId;
    if (!id || get().pending) return;
    set({ pending: "unload", error: null });
    try {
      const status = await backend.unloadModel(id);
      if (get().providerId === id) set({ status });
    } catch (error) {
      if (get().providerId === id) set({ error: messageOf(error) });
    } finally {
      if (get().providerId === id) set({ pending: null });
    }
  },
}));
