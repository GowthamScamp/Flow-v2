/**
 * Dependency-free settings route metadata shared by the eager shell and the
 * lazy settings surface. Keep UI/component imports out of this module so merely
 * validating a settings URL cannot pull the complete drawer into the entry.
 */
export type Section =
  | "providers"
  | "workspaces"
  | "permissions"
  | "apps"
  | "browser"
  | "connectors"
  | "research"
  | "code-graph"
  | "memory"
  | "agent"
  | "chat"
  | "usage"
  | "appearance"
  | "shortcuts"
  | "privacy"
  | "desktop"
  | "diagnostics"
  | "audit"
  | "about"
  | "limits";

export const SETTINGS_SECTIONS: readonly {
  id: Exclude<Section, "limits">;
  label: string;
  description: string;
}[] = [
  { id: "providers", label: "Providers & models", description: "Ollama and OpenRouter" },
  { id: "workspaces", label: "Workspaces", description: "The folders Code works in" },
  {
    id: "permissions",
    label: "Permissions & sandbox",
    description: "What Flow may do without asking",
  },
  {
    id: "apps",
    label: "Apps",
    description: "Access · computer use, kept grants, blocked apps",
  },
  { id: "browser", label: "Browser", description: "Access · Flow's own Edge profile" },
  {
    id: "connectors",
    label: "Apps & connectors",
    description: "Extensions · MCP servers, connectors and skills",
  },
  {
    id: "research",
    label: "Search & research",
    description: "Search services, spending and sources",
  },
  {
    id: "code-graph",
    label: "Code graph",
    description: "Indexing, live updates and the repository map",
  },
  { id: "memory", label: "Memory", description: "Recall and the document library" },
  { id: "agent", label: "Agent", description: "Context, output, turns, and retries" },
  {
    id: "chat",
    label: "Instructions & presets",
    description: "Custom instructions, presets, titles, and import",
  },
  {
    id: "usage",
    label: "Usage",
    description: "Work, research and Code, local and API",
  },
  { id: "appearance", label: "Appearance", description: "Theme, text size, and reduced motion" },
  { id: "shortcuts", label: "Keyboard shortcuts", description: "Workbench and navigation keys" },
  { id: "privacy", label: "Privacy & retention", description: "History and audit retention" },
  { id: "desktop", label: "Desktop", description: "Startup, window and notifications" },
  { id: "diagnostics", label: "Diagnostics", description: "Backend health, version, and logs" },
  { id: "audit", label: "Audit log", description: "What the agent did, step by step" },
  {
    id: "about",
    label: "About & license",
    description: "Version, license agreement and third-party notices",
  },
];

/** Every section a URL may name, including the Agent panel's `limits` alias. */
export const SETTINGS_SECTION_IDS: ReadonlySet<Section> = new Set<Section>([
  ...SETTINGS_SECTIONS.map((item) => item.id),
  "limits",
]);
