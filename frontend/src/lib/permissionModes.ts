import type { PermissionMode } from "../api/types";

/**
 * The four ways a coding agent may act (5.6). Stored values keep their
 * original names (`strict`, `supervised`, `full`) so existing settings and
 * conversations stay valid; people see the names below.
 */
export const PERMISSION_MODES: readonly {
  id: PermissionMode;
  label: string;
  description: string;
}[] = [
  {
    id: "strict",
    label: "Plan",
    description: "The agent reads and plans. Nothing in the workspace changes.",
  },
  {
    id: "supervised",
    label: "Ask",
    description: "Edits and commands wait for your approval.",
  },
  {
    id: "auto_edit",
    label: "Auto-edit",
    description: "Edits apply as the agent makes them; commands and commits ask first.",
  },
  {
    id: "full",
    label: "Full auto",
    description:
      "Everything runs except the built-in block list. A command allowlist can narrow it.",
  },
];

export function permissionLabel(mode: string | null | undefined): string {
  return PERMISSION_MODES.find((item) => item.id === mode)?.label ?? "Ask";
}
