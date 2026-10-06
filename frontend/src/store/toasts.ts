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

let counter = 0;

/** Client-side toasts, shown beside the server's notification feed. */
export const useToasts = create<ToastState>((set) => ({
  toasts: [],
  push: (toast) => {
    counter += 1;
    const id = `toast-${counter}`;
    set((state) => ({ toasts: [...state.toasts, { ...toast, id }].slice(-6) }));
    return id;
  },
  dismiss: (id) => set((state) => ({ toasts: state.toasts.filter((item) => item.id !== id) })),
}));

/** Show a toast from anywhere (stores, callbacks, components). */
export function toast(value: Omit<Toast, "id">): string {
  return useToasts.getState().push(value);
}
