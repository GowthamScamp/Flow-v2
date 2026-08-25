import { useEffect, useState } from "react";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useTheme } from "../store/theme";
import { shortcutError } from "../lib/shortcuts";
import { ProviderSettingsPanel } from "./ProviderSettings";
import { AppearanceSection } from "./settings/AppearanceSection";
import { AuditSection } from "./settings/AuditSection";
import { CodeGraphSection } from "./settings/CodeGraphSection";
import { DesktopSection } from "./settings/DesktopSection";
import { LimitSection } from "./settings/LimitSection";
import { PermissionSection } from "./settings/PermissionSection";
import { PrivacySection } from "./settings/PrivacySection";
import { ResearchSection } from "./settings/ResearchSection";
import { WorkspaceSection } from "./settings/WorkspaceSection";

export type Section =
  | "providers"
  | "workspaces"
  | "permissions"
  | "research"
  | "code-graph"
  | "memory"
  | "agent"
  | "appearance"
  | "shortcuts"
  | "privacy"
  | "desktop"
  | "diagnostics"
  | "audit"
  | "limits";

const sections: { id: Section; label: string; description: string }[] = [
  { id: "providers", label: "Providers & models", description: "OpenRouter, Ollama, and vLLM" },
  { id: "workspaces", label: "Workspaces", description: "Projects and recent folders" },
  { id: "permissions", label: "Permissions & sandbox", description: "Approval and execution posture" },
  { id: "research", label: "Search & research", description: "Sources, fetch, and search backends" },
  { id: "code-graph", label: "Code graph", description: "graphify indexing for coding workspaces" },
  { id: "memory", label: "Vector memory", description: "Qdrant, FastEmbed, and health" },
  { id: "agent", label: "Agent", description: "Context, output, turns, and retries" },
  { id: "appearance", label: "Appearance", description: "Theme, scale, and reduced motion" },
  { id: "shortcuts", label: "Keyboard shortcuts", description: "Workbench and navigation keys" },
  { id: "privacy", label: "Privacy & retention", description: "History and audit retention" },
  { id: "desktop", label: "Desktop", description: "Startup and window behavior" },
  { id: "diagnostics", label: "Diagnostics", description: "Backend health, version, and logs" },
  { id: "audit", label: "Audit log", description: "Durable record of approvals and tools" },
];

/**
 * Every section a URL may name.
 *
 * Derived from the nav rather than hand-listed, plus "limits", which has a
 * panel and is deep-linkable but shares the Agent nav entry. App.tsx used to
 * keep a second hand-written copy of this and had already drifted out of step
 * with it.
 */
export const SETTINGS_SECTION_IDS: ReadonlySet<Section> = new Set<Section>([
  ...sections.map((item) => item.id),
  "limits",
]);

export function SettingsView({
  bootstrap,
  initialSection = "providers",
  onSectionChange,
}: {
  bootstrap: Bootstrap;
  /** Report nav moves so the URL keeps naming the section on screen. */
  onSectionChange?: (section: Section) => void;
  initialSection?: Section;
}) {
  const [section, setSection] = useState<Section>(initialSection);
  useEffect(() => setSection(initialSection), [initialSection]);
  const [draft, setDraft] = useState<AppSettings>(bootstrap.settings);
  const [status, setStatus] = useState("");
  const [saving, setSaving] = useState(false);
  const refresh = useApp((state) => state.refresh);
  const adoptTheme = useTheme((state) => state.adopt);

  useEffect(() => {
    // Server-side deletes clear selected profile IDs. Only replace the local
    // draft when the persisted settings revision changes, so health refreshes
    // do not erase unrelated unsaved edits.
    setDraft(bootstrap.settings);
  }, [bootstrap.settings.updated_at]);

  useEffect(() => {
    const appearance = draft.appearance;
    // All three palette axes, not just light/dark: the family and accent
    // pickers below paint live, and closing without saving must put every one
    // of them back the way the persisted settings had them.
    adoptTheme(appearance);
    document.documentElement.style.fontSize = `${Math.round(appearance.font_scale * 100)}%`;
    document.documentElement.classList.toggle("reduced-motion", appearance.reduced_motion);
    return () => {
      const persisted = bootstrap.settings.appearance;
      adoptTheme(persisted);
      document.documentElement.style.fontSize = `${Math.round(persisted.font_scale * 100)}%`;
      document.documentElement.classList.toggle("reduced-motion", persisted.reduced_motion);
    };
  }, [
    bootstrap.settings.appearance,
    draft.appearance,
    adoptTheme,
  ]);

  async function saveSettings(next = draft) {
    const invalidShortcut = shortcutError(next.keyboard_shortcuts);
    if (invalidShortcut) {
      setStatus(invalidShortcut);
      return;
    }
    setSaving(true);
    try {
      const saved = await backend.saveSettings(next);
      let desktopWarning = "";
      if (window.openFridayDesktop) {
        try {
          await window.openFridayDesktop.applyDesktopSettings(saved.desktop);
        } catch (error) {
          desktopWarning = error instanceof Error ? error.message : String(error);
        }
      }
      setDraft(saved);
      setStatus(
        desktopWarning
          ? `Settings saved, but desktop preferences could not be applied: ${desktopWarning}`
          : "Settings saved"
      );
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  const current = sections.find((item) => item.id === section);
  /** Sections that own their own save affordance, so the footer stays hidden. */
  const selfSaving: Section[] = ["providers", "workspaces", "permissions", "audit"];

  return (
    <div className="settings-layout">
      <nav className="settings-nav" aria-label="Settings sections">
        <div className="settings-heading">
          <p className="eyebrow">Configuration</p>
          <h1>Settings</h1>
        </div>
        {sections.map((item) => (
          <button
            aria-current={section === item.id ? "page" : undefined}
            key={item.id}
            className={section === item.id ? "active" : ""}
            onClick={() => {
              setSection(item.id);
              setStatus("");
              onSectionChange?.(item.id);
            }}
          >
            <strong>{item.label}</strong>
            <span>{item.description}</span>
          </button>
        ))}
      </nav>

      <section className="settings-content">
        <header>
          <p className="eyebrow">{current?.description}</p>
          <h2>{current?.label}</h2>
        </header>

        {section === "providers" && (
          <ProviderSettingsPanel
            bootstrap={bootstrap}
            refresh={refresh}
            onSelect={(selected_provider_id) =>
              saveSettings({ ...draft, selected_provider_id })
            }
            onRuntimeChange={() => undefined}
          />
        )}
        {section === "workspaces" && (
          <WorkspaceSection
            bootstrap={bootstrap}
            refresh={refresh}
            onSelect={(selected_workspace_id) =>
              saveSettings({ ...draft, selected_workspace_id })
            }
            onRuntimeChange={() => undefined}
          />
        )}
        {section === "permissions" && (
          <PermissionSection bootstrap={bootstrap} refresh={refresh} />
        )}
        {section === "research" && (
          <ResearchSection
            bootstrap={bootstrap}
            refresh={refresh}
            draft={draft}
            setDraft={setDraft}
            onDeactivate={async (profileId) => {
              // Only clear the selection if the deleted profile was the one
              // selected; otherwise a delete elsewhere would silently switch
              // research off.
              if (
                bootstrap.settings.research.selected_search_profile_id !== profileId
              ) {
                await refresh();
                return;
              }
              await saveSettings({
                ...bootstrap.settings,
                research: {
                  ...bootstrap.settings.research,
                  selected_search_profile_id: null,
                  search_backend: "disabled",
                  searxng_base_url: null,
                },
              });
            }}
          />
        )}
        {section === "code-graph" && (
          <CodeGraphSection draft={draft} setDraft={setDraft} />
        )}
        {(section === "agent" || section === "limits") && (
          <LimitSection draft={draft} setDraft={setDraft} />
        )}
        {(section === "privacy" || section === "memory") && (
          <PrivacySection draft={draft} setDraft={setDraft} />
        )}
        {(section === "appearance" || section === "shortcuts") && (
          <AppearanceSection draft={draft} setDraft={setDraft} />
        )}
        {(section === "desktop" || section === "diagnostics") && (
          <DesktopSection bootstrap={bootstrap} draft={draft} setDraft={setDraft} />
        )}
        {section === "audit" && <AuditSection />}

        {!selfSaving.includes(section) && (
          <div className="settings-footer">
            <span role="status">{status}</span>
            <button
              className="primary-action"
              disabled={saving}
              onClick={() => void saveSettings()}
            >
              {saving ? "Saving…" : "Save changes"}
            </button>
          </div>
        )}
      </section>
    </div>
  );
}
