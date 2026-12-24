import { create } from "zustand";

/**
 * The user's own shells, one per workspace, as the rest of the app sees them:
 * whether one is running and how it ended. The terminals themselves live in
 * `components/shellSessions`, which loads xterm.js and so only with the first
 * shell; this says enough for the panel to show its tab without loading it.
 */
export type ShellState = "connecting" | "open" | "exited" | "error";

export interface ShellInfo {
  state: ShellState;
  /** Why it ended, when it has. */
  message: string;
}

export const useShells = create<{ shells: Record<string, ShellInfo> }>(() => ({ shells: {} }));

export function noteShell(workspaceId: string, info: ShellInfo | null): void {
  useShells.setState((state) => {
    const shells = { ...state.shells };
    if (info) shells[workspaceId] = info;
    else delete shells[workspaceId];
    return { shells };
  });
}

export function isRunning(info: ShellInfo | undefined): boolean {
  return info?.state === "connecting" || info?.state === "open";
}
