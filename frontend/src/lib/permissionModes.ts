import type { PermissionMode } from "../api/types";

/**
 * The ways a coding agent may act (5.6). Stored values keep their original names
 * (`strict`, `supervised`, `auto_edit`) so existing settings and conversations stay
 * valid; people see the names below.
 */
interface PermissionModeInfo {
  id: PermissionMode;
  label: string;
  description: string;
}

/** What the picker offers. */
export const PERMISSION_MODES: readonly PermissionModeInfo[] = [
  {
    id: "ask_only",
    label: "Ask",
    description: "The agent reads and answers. It changes nothing and runs nothing.",
  },
  {
    id: "strict",
    label: "Plan",
    description:
      "The agent reads and writes a plan. You approve it, and it continues as Edit or Auto.",
  },
  {
    id: "supervised",
    label: "Edit",
    description: "Edits and commands wait for your approval.",
  },
  {
    id: "auto_edit",
    label: "Auto",
    description:
      "Edits apply and safe commands run: tests, formatters, linters, reads. Deletes, other commands and network access ask first.",
  },
];

/** A workspace option in Settings, behind its own confirmation: not one click away. */
export const FULL_AUTO: PermissionModeInfo = {
  id: "full",
  label: "Full auto",
  description:
    "Everything runs except the built-in block list. A command allowlist can narrow it. Secrets and network access still ask.",
};

export const ALL_PERMISSION_MODES: readonly PermissionModeInfo[] = [...PERMISSION_MODES, FULL_AUTO];

/** Where a folder's commands run, by the stored value (`execution_profile`). */
export const EXECUTION_PROFILE_LABEL: Record<"no_exec" | "docker" | "trusted_host", string> = {
  no_exec: "Commands off",
  docker: "In a Docker container",
  trusted_host: "On this computer",
};
