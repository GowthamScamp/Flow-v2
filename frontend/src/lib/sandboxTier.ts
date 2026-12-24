/**
 * What a sandbox name means for the person: how far a command can reach.
 *
 * Auto runs safe-listed commands unasked and only a command that may need the network
 * asks about it (ADR-048), so this has to be visible: on this computer those limits are
 * questions about intent, and only Docker really enforces them.
 */
export interface SandboxTier {
  label: string;
  tone: "open" | "isolated" | "off";
  detail: string;
}

export function sandboxTier(name: string | null | undefined): SandboxTier | null {
  if (!name) return null;
  if (name.startsWith("docker")) {
    return {
      label: "In Docker",
      tone: "isolated",
      detail: "Commands run in a container, with no network unless a command is allowed it.",
    };
  }
  if (name === "no-exec") {
    return {
      label: "Commands off",
      tone: "off",
      detail:
        "This folder does not run commands. Change that in Settings → Permissions & sandbox → “Where commands run”.",
    };
  }
  if (name === "trusted-host" || name === "local") {
    return {
      label: "On this computer",
      tone: "open",
      detail:
        "Commands run on this computer with your access, and nothing stops them reaching the network. Approvals and the command rules decide what runs, not isolation.",
    };
  }
  return null;
}
