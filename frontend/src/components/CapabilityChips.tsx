import { FolderGit2, Globe, Network } from "lucide-react";
import { useSession } from "../store/session";

/**
 * Compact capability chips fed by the capabilities_updated stream: active
 * search adapter (including fallback state), code-graph status, workspace.
 */
export function CapabilityChips({
  onOpenSettings,
}: {
  /** Lets a chip that reports a problem open the section that fixes it. */
  onOpenSettings?: (section: string) => void;
}) {
  const capabilities = useSession((s) => s.capabilities);
  if (!capabilities) return null;

  const chips: {
    key: string;
    icon: React.ReactNode;
    label: string;
    tone: string;
    title: string;
    /** Settings section to open. Present only when there is something to fix. */
    fix?: string;
  }[] = [];

  if (capabilities.mode === "research" || capabilities.webSearchAvailable) {
    const search = capabilities.search ?? "";
    const label = search
      ? search.replace(/^auto:/, "")
      : capabilities.webSearchAvailable
        ? "web search"
        : "model knowledge";
    chips.push({
      key: "search",
      icon: <Globe size={12} aria-hidden />,
      label,
      tone: capabilities.webSearchAvailable ? "ok" : "off",
      title: capabilities.webSearchAvailable
        ? `Web search via ${label}`
        : "Web search unavailable — answers use model knowledge",
      fix: capabilities.webSearchAvailable ? undefined : "research",
    });
  }

  if (capabilities.mode === "coding" && capabilities.codeGraph) {
    chips.push({
      key: "graph",
      icon: <Network size={12} aria-hidden />,
      label:
        capabilities.codeGraph === "ready"
          ? "graph ready"
          : capabilities.codeGraph === "building"
            ? "graph building"
            : "no graph",
      tone:
        capabilities.codeGraph === "ready"
          ? "ok"
          : capabilities.codeGraph === "building"
            ? "warn"
            : "off",
      title:
        capabilities.codeGraph === "ready"
          ? "Code knowledge graph is built — the agent can answer structural questions"
          : capabilities.codeGraph === "building"
            ? "Code knowledge graph is building in the background"
            : // The session has no graph when it is switched off in Settings
              // or no workspace is attached (ws.py); nothing needs installing.
              "Code graph unavailable: it is switched off in Settings, or no workspace is attached",
      fix: capabilities.codeGraph === "unavailable" ? "code-graph" : undefined,
    });
  }

  if (capabilities.mode === "coding") {
    chips.push({
      key: "workspace",
      icon: <FolderGit2 size={12} aria-hidden />,
      label: capabilities.workspaceAvailable ? "workspace" : "no workspace",
      tone: capabilities.workspaceAvailable ? "ok" : "off",
      title: capabilities.workspaceAvailable
        ? "A workspace is attached"
        : "No workspace attached — coding tools are unavailable",
      fix: capabilities.workspaceAvailable ? undefined : "workspaces",
    });
  }

  if (chips.length === 0) return null;
  return (
    // `role="group"`: aria-label on a bare div is not exposed to assistive
    // technology, so this strip had an accessible name that reached nobody.
    <div className="capability-chips" role="group" aria-label="Session capabilities">
      {chips.map((chip) => {
        const className = `capability-chip capability-${chip.tone}`;
        // A chip that reports something broken should lead somewhere. These
        // were inert spans, so "no graph" named a problem and offered no way
        // to act on it.
        return chip.fix && onOpenSettings ? (
          <button
            key={chip.key}
            type="button"
            className={`${className} capability-actionable`}
            title={`${chip.title}. Opens Settings.`}
            onClick={() => onOpenSettings(chip.fix as string)}
          >
            {chip.icon}
            {chip.label}
          </button>
        ) : (
          <span key={chip.key} className={className} title={chip.title}>
            {chip.icon}
            {chip.label}
          </span>
        );
      })}
    </div>
  );
}
