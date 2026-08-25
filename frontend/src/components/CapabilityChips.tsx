import { FolderGit2, Globe, Network } from "lucide-react";
import { useSession } from "../store/session";

/**
 * Compact capability chips fed by the capabilities_updated stream: active
 * search adapter (including fallback state), code-graph status, workspace.
 */
export function CapabilityChips() {
  const capabilities = useSession((s) => s.capabilities);
  if (!capabilities) return null;

  const chips: { key: string; icon: React.ReactNode; label: string; tone: string; title: string }[] = [];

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
            : "Code knowledge graph unavailable (install graphify or enable it in Settings)",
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
    });
  }

  if (chips.length === 0) return null;
  return (
    <div className="capability-chips" aria-label="Session capabilities">
      {chips.map((chip) => (
        <span key={chip.key} className={`capability-chip capability-${chip.tone}`} title={chip.title}>
          {chip.icon}
          {chip.label}
        </span>
      ))}
    </div>
  );
}
