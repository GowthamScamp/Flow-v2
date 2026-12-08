import { useEffect, useRef, useState } from "react";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useTheme } from "../store/theme";
import { shortcutError } from "../lib/shortcuts";
import { ProviderSettingsPanel } from "./ProviderSettings";
import { AboutSection } from "./settings/AboutSection";
import { AppearanceSection } from "./settings/AppearanceSection";
import { AppsSection } from "./settings/AppsSection";
import { AuditSection } from "./settings/AuditSection";
import { ChatSection } from "./settings/ChatSection";
import { CodeGraphSection } from "./settings/CodeGraphSection";
import { DesktopSection } from "./settings/DesktopSection";
import { LimitSection } from "./settings/LimitSection";
import { PermissionSection } from "./settings/PermissionSection";
import { PrivacySection } from "./settings/PrivacySection";
import { LocalModelSection } from "./settings/LocalModelSection";
import { McpSection } from "./settings/McpSection";
import { ResearchSection } from "./settings/ResearchSection";
import { UsageSection } from "./settings/UsageSection";
import { WorkspaceSection } from "./settings/WorkspaceSection";
import { SETTINGS_SECTIONS, type Section } from "./settingsSections";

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
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const refresh = useApp((state) => state.refresh);
  const adoptTheme = useTheme((state) => state.adopt);

  const settingsRef = useRef(bootstrap.settings);
  settingsRef.current = bootstrap.settings;
  const draftRef = useRef(draft);
  draftRef.current = draft;
  /** The last settings the server confirmed, serialized, to tell edits apart. */
  const savedRef = useRef(JSON.stringify(bootstrap.settings));
  const saveRef = useRef<(next?: AppSettings) => Promise<void>>(async () => undefined);

  useEffect(() => {
    // Server-side deletes clear selected profile IDs. Only replace the local
    // draft when the persisted settings revision changes, so health refreshes
    // do not erase unrelated edits that are still being saved.
    setDraft(settingsRef.current);
    savedRef.current = JSON.stringify(settingsRef.current);
  }, [bootstrap.settings.updated_at]);

  // Changes save as they are made (spec: "changes save immediately"): no Save
  // button to forget, and nothing lost when the drawer closes (B-016).
  useEffect(() => {
    if (JSON.stringify(draft) === savedRef.current) return;
    const invalid = shortcutError(draft.keyboard_shortcuts);
    if (invalid) {
      setStatus(invalid);
      setSaveState("error");
      return;
    }
    setSaveState("saving");
    const timer = window.setTimeout(() => void saveRef.current(draft), 600);
    return () => window.clearTimeout(timer);
  }, [draft]);

  // Closing the drawer flushes an edit still inside the debounce window.
  useEffect(
    () => () => {
      const pending = draftRef.current;
      if (JSON.stringify(pending) === savedRef.current) return;
      if (shortcutError(pending.keyboard_shortcuts)) return;
      void backend
        .saveSettings(pending)
        .then(() => refresh())
        .catch(() => undefined);
    },
    [refresh],
  );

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
  }, [bootstrap.settings.appearance, draft.appearance, adoptTheme]);

  async function saveSettings(next = draft) {
    const invalidShortcut = shortcutError(next.keyboard_shortcuts);
    if (invalidShortcut) {
      setStatus(invalidShortcut);
      setSaveState("error");
      return;
    }
    setSaveState("saving");
    const sent = JSON.stringify(next);
    try {
      const saved = await backend.saveSettings(next);
      let desktopWarning = "";
      if (window.flowDesktop) {
        try {
          await window.flowDesktop.applyDesktopSettings(saved.desktop);
        } catch (error) {
          desktopWarning = error instanceof Error ? error.message : String(error);
        }
      }
      savedRef.current = JSON.stringify(saved);
      // Edits made while this save was in flight are kept and saved next; only
      // an unchanged draft adopts the server's copy.
      if (JSON.stringify(draftRef.current) === sent) setDraft(saved);
      else setDraft({ ...draftRef.current, updated_at: saved.updated_at });
      setStatus(
        desktopWarning
          ? `Saved, but desktop preferences could not be applied: ${desktopWarning}`
          : "",
      );
      setSaveState(desktopWarning ? "error" : "saved");
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
      setSaveState("error");
    }
  }

  saveRef.current = saveSettings;

  const current = SETTINGS_SECTIONS.find((item) => item.id === section);
  /**
   * Sections that own their own save affordance, or have nothing to save, so
   * the footer stays hidden.
   */
  const selfSaving: Section[] = [
    "providers",
    "workspaces",
    "permissions",
    "audit",
    "diagnostics",
    "about",
  ];

  return (
    <div className="settings-layout">
      {/* No heading of its own: the drawer that hosts this already titles it
          "Settings", and a second "Settings" just below read as a glitch. */}
      {/* Below 820px the nav row cannot show 13 sections; a picker can (B-037). */}
      <label className="settings-nav-select">
        <span className="sr-only">Settings section</span>
        <select
          value={section === "limits" ? "agent" : section}
          onChange={(event) => {
            const next = event.target.value as Section;
            setSection(next);
            setStatus("");
            onSectionChange?.(next);
          }}
        >
          {SETTINGS_SECTIONS.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <nav className="settings-nav" aria-label="Settings sections">
        {SETTINGS_SECTIONS.map((item) => (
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
          <>
            <ProviderSettingsPanel
              bootstrap={bootstrap}
              refresh={refresh}
              onSelect={(selected_provider_id) => saveSettings({ ...draft, selected_provider_id })}
              onRuntimeChange={() => undefined}
            />
            {bootstrap.providers.some((provider) => provider.kind === "ollama") && (
              <LocalModelSection draft={draft} setDraft={setDraft} />
            )}
          </>
        )}
        {section === "workspaces" && (
          <WorkspaceSection
            bootstrap={bootstrap}
            refresh={refresh}
            onSelect={(selected_workspace_id) => saveSettings({ ...draft, selected_workspace_id })}
            onRuntimeChange={() => undefined}
          />
        )}
        {section === "permissions" && <PermissionSection bootstrap={bootstrap} refresh={refresh} />}
        {(section === "apps" || section === "browser") && (
          <AppsSection draft={draft} setDraft={setDraft} view={section} />
        )}
        {section === "connectors" && <McpSection draft={draft} setDraft={setDraft} />}
        {section === "research" && (
          <ResearchSection
            bootstrap={bootstrap}
            refresh={refresh}
            draft={draft}
            setDraft={setDraft}
            onSelectProfile={(research) => saveSettings({ ...draft, research })}
            onDeactivate={async (profileId) => {
              // Only clear the selection if the deleted profile was the one
              // selected; otherwise a delete elsewhere would silently switch
              // research off.
              if (bootstrap.settings.research.selected_search_profile_id !== profileId) {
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
        {section === "code-graph" && <CodeGraphSection draft={draft} setDraft={setDraft} />}
        {(section === "agent" || section === "limits") && (
          <LimitSection draft={draft} setDraft={setDraft} />
        )}
        {section === "chat" && <ChatSection draft={draft} setDraft={setDraft} />}
        {section === "usage" && <UsageSection draft={draft} setDraft={setDraft} />}
        {(section === "privacy" || section === "memory") && (
          <PrivacySection draft={draft} setDraft={setDraft} view={section} />
        )}
        {(section === "appearance" || section === "shortcuts") && (
          <AppearanceSection draft={draft} setDraft={setDraft} view={section} />
        )}
        {(section === "desktop" || section === "diagnostics") && (
          <DesktopSection bootstrap={bootstrap} draft={draft} setDraft={setDraft} view={section} />
        )}
        {section === "audit" && <AuditSection />}
        {section === "about" && <AboutSection />}

        {!selfSaving.includes(section) && (
          <div className={`settings-footer settings-autosave ${saveState}`}>
            <span role="status" aria-live="polite">
              {saveState === "saving"
                ? "Saving…"
                : saveState === "saved"
                  ? "All changes saved"
                  : saveState === "error"
                    ? status || "Changes could not be saved."
                    : "Changes save automatically."}
            </span>
            {saveState === "error" && (
              <button className="quiet-action" onClick={() => void saveSettings()}>
                Try again
              </button>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
