import type { PermissionMode } from "../api/types";

/**
 * The ways a coding agent may act (5.6). Stored values keep their original names
 * (`strict`, `supervised`, `auto_edit`) so existing settings and conversations stay
 * valid; people see the names below.
 */
interface PermissionModeInfo {
  id: PermissionMode;
  label: string;
  /** The whole of it, for Settings and the tooltip. */
  description: string;
  /** The same in a few words, for the composer's menu. */
  hint: string;
}

/** What the picker offers. */
export const PERMISSION_MODES: readonly PermissionModeInfo[] = [
  {
    id: "ask_only",
    label: "Ask",
    description: "The agent reads and answers. It changes nothing and runs nothing.",
    hint: "Reads and answers. Changes nothing.",
  },
  {
    id: "strict",
    label: "Plan",
    description:
      "The agent reads and writes a plan. You approve it, and it continues as Edit or Auto.",
    hint: "Writes a plan for you to approve first.",
  },
  {
    id: "supervised",
    label: "Edit",
    description: "Edits and commands wait for your approval.",
    hint: "Asks before each edit and command.",
  },
  {
    id: "auto_edit",
    label: "Auto",
    description:
      "Edits apply and safe commands run: tests, formatters, linters, reads. Deletes, other commands and network access ask first.",
    hint: "Edits and runs tests. Asks about the rest.",
  },
];

/** A workspace option in Settings, behind its own confirmation: not one click away. */
export const FULL_AUTO: PermissionModeInfo = {
  id: "full",
  label: "Full auto",
  description:
    "Runs edits and commands in your project without asking. Secrets, the network, anything outside the project and changes to Windows still ask. Only Docker truly isolates commands.",
  hint: "Runs almost everything without asking.",
};

export const ALL_PERMISSION_MODES: readonly PermissionModeInfo[] = [...PERMISSION_MODES, FULL_AUTO];

/** Where a folder's commands run, by the stored value (`execution_profile`). */
export const EXECUTION_PROFILE_LABEL: Record<"no_exec" | "docker" | "trusted_host", string> = {
  no_exec: "Commands off",
  docker: "In a Docker container",
  trusted_host: "On this computer",
};
