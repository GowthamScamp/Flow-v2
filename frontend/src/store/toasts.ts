import { create } from "zustand";

export interface ToastAction {
  label: string;
  run: () => void;
}

export interface Toast {
  id: string;
  level: "info" | "success" | "warning" | "error";
  title: string;
  message?: string;
  /** For example "Undo". Running it dismisses the toast. */
  action?: ToastAction;
  /** Milliseconds before auto-dismiss; errors stay until dismissed by default. */
  timeoutMs?: number;
}

interface ToastState {
  toasts: Toast[];
  push: (toast: Omit<Toast, "id">) => string;
  dismiss: (id: string) => void;
}

/** More than this at once, and the oldest go. */
const MAX_TOASTS = 6;

/**
 * Those to keep when one more comes. One that offers something stays until its
 * own time is over: a delete's Undo is the only way back, and it was pushed out
 * by the seventh message. The new one stays too; it has not been read.
 */
function kept(toasts: Toast[]): Toast[] {
  let extra = toasts.length - MAX_TOASTS;
  return toasts.filter((item, index) => item.action || index === toasts.length - 1 || extra-- <= 0);
}

let counter = 0;

/** Client-side toasts, shown beside the server's notification feed. */
export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  push: (toast) => {
    counter += 1;
    const id = `toast-${counter}`;
    set((state) => ({ toasts: kept([...state.toasts, { ...toast, id }]) }));
    return id;
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((item) => item.id !== id) })),
}));

/** Show a toast from anywhere (stores, callbacks, components). */
export function toast(value: Omit<Toast, "id">): string {
  return useToasts.getState().push(value);
}
