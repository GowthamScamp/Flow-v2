import { useCallback, useEffect, useRef, useState } from "react";
import { backend } from "../api/client";
import type { AppSettings, Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { useTheme } from "../store/theme";
import { toast } from "../store/toasts";
import { rebase, sameSettings } from "../lib/mergeSettings";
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
import { stopKeyLabel } from "./settings/StopKeyRow";
import { UsageSection } from "./settings/UsageSection";
import { WorkspaceSection } from "./settings/WorkspaceSection";
import { SETTINGS_SECTIONS, type Section } from "./settingsSections";

/** Theme, scale and motion, as chosen, on the whole app. */
function paintAppearance(
  appearance: AppSettings["appearance"],
  adoptTheme: (next: AppSettings["appearance"]) => void,
): void {
  adoptTheme(appearance);
  document.documentElement.style.fontSize = `${Math.round(appearance.font_scale * 100)}%`;
  document.documentElement.classList.toggle("reduced-motion", appearance.reduced_motion);
}

/** How long an edit rests before it is saved, so typing is one save. */
const SAVE_DELAY_MS = 600;

/** Save the settings, then hand the desktop shell the ones it applies itself. */
async function persist(
  settings: AppSettings,
): Promise<{ saved: AppSettings; desktopWarning: string }> {
  const saved = await backend.saveSettings(settings);
  if (!window.flowDesktop) return { saved, desktopWarning: "" };
  try {
    const applied = await window.flowDesktop.applyDesktopSettings(saved.desktop);
    return {
      saved,
      // Said here too, not only by Windows: this is where the key was chosen.
      desktopWarning:
        applied?.stop_key_works === false
          ? `another app uses ${stopKeyLabel(saved.desktop.stop_key)}, so the stop key does not work. Choose another one in Keyboard shortcuts.`
          : "",
    };
  } catch (error) {
    return { saved, desktopWarning: error instanceof Error ? error.message : String(error) };
  }
}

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
  const [draft, setDraftState] = useState<AppSettings>(bootstrap.settings);
  const [status, setStatus] = useState("");
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const refresh = useApp((state) => state.refresh);
  const adoptTheme = useTheme((state) => state.adopt);

  const settingsRef = useRef(bootstrap.settings);
  settingsRef.current = bootstrap.settings;
  /** The newest draft, ahead of the render that will show it. */
  const draftRef = useRef(draft);
  /** The settings the server last confirmed: what tells an edit apart. */
  const savedRef = useRef(bootstrap.settings);

  const replaceDraft = useCallback((next: AppSettings) => {
    draftRef.current = next;
    setDraftState(next);
  }, []);

  /**
   * An edit from a section. It was made on this render's draft, which may be
   * behind by the time it arrives (a question was answered first, a key was
   * stored meanwhile), so only what it changed is applied to the newest one.
   */
  function setDraft(next: AppSettings) {
    replaceDraft(rebase(draft, next, draftRef.current));
  }

  useEffect(() => {
    // The settings changed outside this window: a removed model, a folder's
    // own update, "Always allow" in a session. Take that in under whatever is
    // still being edited here, rather than over it.
    const server = settingsRef.current;
    if (new Date(server.updated_at) < new Date(savedRef.current.updated_at)) return;
    replaceDraft(rebase(savedRef.current, draftRef.current, server));
    savedRef.current = server;
  }, [bootstrap.settings.updated_at, replaceDraft]);

  // What this window opened with may be old: a session's "Always allow" saves
  // a rule without reloading the app. Saved whole, old settings would undo it.
  useEffect(() => {
    void refresh();
  }, [refresh]);

  // One save at a time, in order: two at once could land the wrong way round.
  const queue = useRef<Promise<void>>(Promise.resolve());
  /** What the last save left undone: all of it, or the desktop shell's part. */
  const undone = useRef<"save" | "desktop" | null>(null);
  const saving = useRef(false);
  const save = useCallback((): Promise<void> => {
    queue.current = queue.current.then(async () => {
      const sent = draftRef.current;
      if (sameSettings(sent, savedRef.current) && undone.current === null) return;
      setSaveState("saving");
      saving.current = true;
      try {
        const { saved, desktopWarning } = await persist(sent);
        // Edits made while this was saving are kept, and saved next.
        const next = rebase(sent, draftRef.current, saved);
        savedRef.current = saved;
        undone.current = desktopWarning ? "desktop" : null;
        replaceDraft(next);
        setStatus(
          desktopWarning
            ? `Saved, but desktop preferences could not be applied: ${desktopWarning}`
            : "",
        );
        setSaveState(desktopWarning ? "error" : "saved");
      } catch (error) {
        undone.current = "save";
        setStatus(error instanceof Error ? error.message : String(error));
        setSaveState("error");
        return;
      } finally {
        saving.current = false;
      }
      await refresh();
    });
    return queue.current;
  }, [refresh, replaceDraft]);

  // Changes save as they are made (spec: "changes save immediately"): no Save
  // button to forget, and nothing lost when the drawer closes (B-016).
  useEffect(() => {
    if (sameSettings(draft, savedRef.current)) {
      // The edit that failed to save, or was waiting to, was taken back.
      if (undone.current === "save") undone.current = null;
      if (!saving.current && undone.current === null) {
        setSaveState((now) => (now === "saving" || now === "error" ? "idle" : now));
      }
      return;
    }
    setSaveState("saving");
    const timer = window.setTimeout(() => void save(), SAVE_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [draft, save]);

  // Closing flushes an edit still inside the delay, or one that failed. With
  // the window gone there is nowhere here to say it failed, so a toast does.
  useEffect(
    () => () => {
      void queue.current.then(async () => {
        const pending = draftRef.current;
        if (sameSettings(pending, savedRef.current)) return;
        try {
          savedRef.current = (await persist(pending)).saved;
          await refresh();
        } catch (error) {
          paintAppearance(savedRef.current.appearance, adoptTheme);
          toast({
            level: "error",
            title: "Your last change in Settings was not saved",
            message: error instanceof Error ? error.message : String(error),
          });
        }
      });
    },
    [adoptTheme, refresh],
  );

  // Appearance shows as it is chosen. Every change is saved, so there is
  // nothing to put back when the window closes.
  useEffect(() => paintAppearance(draft.appearance, adoptTheme), [draft.appearance, adoptTheme]);

  /** A choice that applies now rather than after the delay. */
  function change(patch: Partial<AppSettings>): Promise<void> {
    replaceDraft({ ...draftRef.current, ...patch });
    return save();
  }

  // A section opens at its top, and its entry in the list is in view.
  const contentRef = useRef<HTMLElement>(null);
  const navRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (contentRef.current) contentRef.current.scrollTop = 0;
    if (contentRef.current?.parentElement) contentRef.current.parentElement.scrollTop = 0;
    navRef.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest" });
  }, [section]);

  function openSection(next: Section) {
    setSection(next);
    onSectionChange?.(next);
  }

  const shown = section === "limits" ? "agent" : section;
  const current = SETTINGS_SECTIONS.find((item) => item.id === shown);
  /** Sections with nothing here to save, or that say so where it happens. */
  const quiet: Section[] = ["providers", "workspaces", "audit", "diagnostics", "about"];
  // A failed save is said in every section: the settings are saved as one.
  const showFooter = !quiet.includes(section) || saveState !== "idle";

  return (
    <div className="settings-layout">
      {/* No heading of its own: the drawer that hosts this already titles it
          "Settings", and a second "Settings" just below read as a glitch. */}
      {/* Below 820px a row cannot show every section; a picker can (B-037). */}
      <label className="settings-nav-select">
        <span className="sr-only">Settings section</span>
        <select value={shown} onChange={(event) => openSection(event.target.value as Section)}>
          {SETTINGS_SECTIONS.map((item) => (
            <option key={item.id} value={item.id}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <nav className="settings-nav" aria-label="Settings sections" ref={navRef}>
        {SETTINGS_SECTIONS.map((item) => (
          <button
            aria-current={shown === item.id ? "page" : undefined}
            key={item.id}
            className={shown === item.id ? "active" : ""}
            onClick={() => openSection(item.id)}
          >
            <strong>{item.label}</strong>
            <span>{item.description}</span>
          </button>
        ))}
      </nav>

      <section className="settings-content" ref={contentRef}>
        <header>
          <p className="eyebrow">{current?.description}</p>
          <h2>{current?.label}</h2>
        </header>

        {section === "providers" && (
          <>
            <ProviderSettingsPanel
              bootstrap={bootstrap}
              refresh={refresh}
              onSelect={(selected_provider_id) => change({ selected_provider_id })}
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
            onSelect={(selected_workspace_id) => change({ selected_workspace_id })}
            onRuntimeChange={() => undefined}
          />
        )}
        {section === "permissions" && (
          <PermissionSection
            bootstrap={bootstrap}
            refresh={refresh}
            draft={draft}
            setDraft={setDraft}
          />
        )}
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
            onSelectProfile={(research) => {
              setDraft({ ...draft, research });
              return save();
            }}
            onDeactivate={async (profileId) => {
              // Only clear the selection if the deleted profile was the one
              // selected; otherwise a delete elsewhere would silently switch
              // research off.
              const { research } = draftRef.current;
              if (research.selected_search_profile_id === profileId) {
                await change({
                  research: {
                    ...research,
                    selected_search_profile_id: null,
                    search_backend: "disabled",
                    searxng_base_url: null,
                  },
                });
              }
              // The list of services is not part of the settings.
              await save();
              await refresh();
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

        {showFooter && (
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
              <button className="quiet-action" onClick={() => void save()}>
                Try again
              </button>
            )}
          </div>
        )}
      </section>
    </div>
  );
}
