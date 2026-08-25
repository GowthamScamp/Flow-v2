import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { backend } from "../api/client";
import type {
  AppSettings,
  Bootstrap,
  PermissionCapability,
  PermissionDecision,
  PermissionMap,
  SearchProfile,
  SearchProfileKind,
} from "../api/types";
import { useApp } from "../store/app";
import { THEME_ACCENTS, THEME_FAMILIES, useTheme } from "../store/theme";
import { useConfirm } from "./ConfirmDialog";
import { ProviderSettingsPanel } from "./ProviderSettings";
import {
  configuredShortcut,
  shortcutError,
  SHORTCUT_DEFINITIONS,
  type ShortcutAction,
} from "../lib/shortcuts";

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

  return (
    <div className="settings-layout">
      <nav className="settings-nav" aria-label="Settings sections">
        <div className="settings-heading"><p className="eyebrow">Configuration</p><h1>Settings</h1></div>
        {sections.map((item) => <button aria-current={section === item.id ? "page" : undefined} key={item.id} className={section === item.id ? "active" : ""} onClick={() => { setSection(item.id); setStatus(""); onSectionChange?.(item.id); }}><strong>{item.label}</strong><span>{item.description}</span></button>)}
      </nav>
      <section className="settings-content">
        <header><p className="eyebrow">{sections.find((item) => item.id === section)?.description}</p><h2>{sections.find((item) => item.id === section)?.label}</h2></header>
        {section === "providers" && <ProviderSettingsPanel bootstrap={bootstrap} refresh={refresh} onSelect={(selected_provider_id) => saveSettings({ ...draft, selected_provider_id })} onRuntimeChange={() => undefined} />}
        {section === "workspaces" && <WorkspaceSettings bootstrap={bootstrap} refresh={refresh} onSelect={(selected_workspace_id) => saveSettings({ ...draft, selected_workspace_id })} onRuntimeChange={() => undefined} />}
        {section === "permissions" && <PermissionSettings bootstrap={bootstrap} refresh={refresh} />}
        {section === "research" && <ResearchSettings bootstrap={bootstrap} refresh={refresh} draft={draft} setDraft={setDraft} onDeactivate={async (profileId) => {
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
        }} />}
        {section === "code-graph" && <CodeGraphSettings draft={draft} setDraft={setDraft} />}
        {(section === "agent" || section === "limits") && <LimitSettings draft={draft} setDraft={setDraft} />}
        {(section === "privacy" || section === "memory") && <PrivacySettings draft={draft} setDraft={setDraft} />}
        {(section === "appearance" || section === "shortcuts") && <AppearanceSettings draft={draft} setDraft={setDraft} />}
        {(section === "desktop" || section === "diagnostics") && <DesktopSettings bootstrap={bootstrap} draft={draft} setDraft={setDraft} />}
        {section === "audit" && <AuditSettings />}
        {!(["providers", "workspaces", "permissions", "audit"] as Section[]).includes(section) && (
          <div className="settings-footer"><span role="status">{status}</span><button className="primary-action" disabled={saving} onClick={() => void saveSettings()}>{saving ? "Saving…" : "Save changes"}</button></div>
        )}
      </section>
    </div>
  );
}

function WorkspaceSettings({ bootstrap, refresh, onSelect, onRuntimeChange }: { bootstrap: Bootstrap; refresh: () => Promise<void>; onSelect: (id: string) => Promise<void>; onRuntimeChange: () => void }) {
  const [status, setStatus] = useState("");
  const confirm = useConfirm();
  async function add() {
    try {
      const path = await window.openFridayDesktop?.selectWorkspace();
      if (!path) {
        setStatus(window.openFridayDesktop ? "No folder selected." : "The native folder picker is available in the desktop app.");
        return;
      }
      const parts = path.split(/[\\/]/).filter(Boolean);
      const name = parts[parts.length - 1] || "Workspace";
      const workspace = await backend.createWorkspace({ name, path, permission_mode: "supervised", execution_profile: "no_exec", trusted: false, research_enabled: false });
      await refresh();
      await onSelect(workspace.id);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }
  async function removeWorkspace(id: string) {
    const workspace = bootstrap.workspaces.find((item) => item.id === id);
    if (
      !(await confirm({
        title: `Remove the workspace profile “${workspace?.name ?? id}”?`,
        body: "Only the profile is removed. The project files on disk are left untouched.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    const wasSelected = bootstrap.settings.selected_workspace_id === id;
    try {
      await backend.deleteWorkspace(id);
      await refresh();
      if (wasSelected) onRuntimeChange();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }
  return <div className="settings-stack">{bootstrap.workspaces.map((workspace) => <article className={`settings-card ${bootstrap.settings.selected_workspace_id === workspace.id ? "selected" : ""}`} key={workspace.id}><div className="settings-card-main"><span className="provider-badge workspace">⌑</span><div><strong>{workspace.name}{bootstrap.settings.selected_workspace_id === workspace.id ? " · active" : ""}</strong><code>{workspace.path}</code><small>{workspace.permission_mode} · {workspace.execution_profile}</small></div></div><div className="card-actions">{bootstrap.settings.selected_workspace_id !== workspace.id && <button onClick={() => void onSelect(workspace.id)}>Use</button>}<button className="danger-link" onClick={() => void removeWorkspace(workspace.id)}>Remove</button></div></article>)}<button className="add-card" onClick={() => void add()}>＋ Select another folder</button>{status && <p className="inline-status">{status}</p>}</div>;
}

const CAPABILITY_LABELS: Record<PermissionCapability, string> = {
  filesystem_read: "Read files",
  filesystem_write: "Write or create files",
  filesystem_delete: "Delete or move files",
  terminal_access: "Use terminal",
  shell_commands: "Run shell commands",
  code_execution: "Execute code and tests",
  package_installation: "Install packages",
  git_read: "Read Git status and history",
  git_write: "Change Git state",
  git_remote: "Use Git remotes or push",
  browser_automation: "Automate a browser",
  mcp_servers: "Invoke MCP servers",
  external_apis: "Access external networks",
  local_models: "Access local model runtimes",
};

const CAPABILITIES = Object.keys(CAPABILITY_LABELS) as PermissionCapability[];
const UNAVAILABLE_CAPABILITIES = new Set<PermissionCapability>([
  "terminal_access",
  "browser_automation",
  "mcp_servers",
]);

function PermissionSettings({
  bootstrap,
  refresh,
}: {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
}) {
  const [status, setStatus] = useState("");
  const confirm = useConfirm();
  const [defaults, setDefaults] = useState<PermissionMap>(
    bootstrap.settings.permissions.defaults
  );
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    setDefaults(bootstrap.settings.permissions.defaults);
  }, [bootstrap.settings.updated_at]);

  async function saveDefaults() {
    setSaving(true);
    try {
      await backend.savePermissionSettings(defaults);
      setStatus("Global permission defaults saved. Active runs keep their existing snapshot.");
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setSaving(false);
    }
  }

  async function update(id: string, value: Record<string, unknown>) {
    try {
      await backend.updateWorkspace(id, value);
      setStatus("Workspace override saved. Active runs keep their existing snapshot.");
      await refresh();
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function changePermission(
    workspace: Bootstrap["workspaces"][number],
    permission_mode: string
  ): Promise<boolean> {
    if (
      permission_mode === "full" &&
      workspace.permission_mode !== "full" &&
      !(await confirm({
        title: `Enable full permissions for “${workspace.name}”?`,
        body: "open Friday stops asking for approval on most actions in this workspace. Hard policy blocks stay active.",
        confirmLabel: "Enable full permissions",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void update(workspace.id, { permission_mode });
    return true;
  }

  async function changeExecution(
    workspace: Bootstrap["workspaces"][number],
    execution_profile: string
  ): Promise<boolean> {
    if (
      execution_profile === "trusted_host" &&
      workspace.execution_profile !== "trusted_host" &&
      !(await confirm({
        title: `Trust “${workspace.name}” for host execution?`,
        body: "Approved commands run directly on this computer, outside Docker. Only do this for a project you control.",
        confirmLabel: "Trust this workspace",
        tone: "danger",
      }))
    ) {
      return false;
    }
    void update(workspace.id, {
      execution_profile,
      trusted: execution_profile === "trusted_host",
    });
    return true;
  }

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>Deterministic capability policy</strong>
        <p>
          Every agent action resolves to allow, ask, or deny. Workspace overrides
          take precedence over these global defaults, while hard security rules
          remain enforced.
        </p>
      </div>

      <article className="settings-card vertical">
        <header className="permission-card-head">
          <div>
            <strong>Global defaults</strong>
            <small>Used when a workspace has no explicit override.</small>
          </div>
          <button
            className="primary-action compact"
            disabled={saving}
            onClick={() => void saveDefaults()}
          >
            {saving ? "Saving…" : "Save defaults"}
          </button>
        </header>
        <div className="permission-grid">
          {CAPABILITIES.map((capability) => (
            <PermissionRow
              key={capability}
              label={CAPABILITY_LABELS[capability]}
              value={defaults[capability]}
              unavailable={UNAVAILABLE_CAPABILITIES.has(capability)}
              onChange={(decision) =>
                setDefaults({ ...defaults, [capability]: decision })
              }
            />
          ))}
        </div>
      </article>

      {bootstrap.workspaces.map((workspace) => (
        <article className="settings-card vertical" key={workspace.id}>
          <header className="permission-card-head">
            <div>
              <strong>{workspace.name}</strong>
              <small>Preset and advanced workspace overrides.</small>
            </div>
          </header>
          <SelectRow
            label="Permission preset"
            value={workspace.permission_mode}
            options={["supervised", "strict", "full"]}
            onChange={(permission_mode) =>
              changePermission(workspace, permission_mode)
            }
          />
          <SelectRow
            label="Execution profile"
            value={workspace.execution_profile}
            options={["no_exec", "docker", "trusted_host"]}
            onChange={(execution_profile) =>
              changeExecution(workspace, execution_profile)
            }
          />
          <ToggleRow
            label="Research tools in coding mode"
            checked={workspace.research_enabled}
            onChange={(research_enabled) =>
              void update(workspace.id, { research_enabled })
            }
          />
          <details className="permission-overrides">
            <summary>Advanced capability overrides</summary>
            <p>Inherit uses the global default shown above.</p>
            <div className="permission-grid">
              {CAPABILITIES.map((capability) => (
                <label className="permission-row" key={capability}>
                  <span>
                    {CAPABILITY_LABELS[capability]}
                    {UNAVAILABLE_CAPABILITIES.has(capability) ? " · unavailable" : ""}
                  </span>
                  <select
                    disabled={UNAVAILABLE_CAPABILITIES.has(capability)}
                    value={workspace.permission_overrides[capability] ?? "inherit"}
                    onChange={(event) => {
                      const permission_overrides = {
                        ...workspace.permission_overrides,
                      };
                      if (event.target.value === "inherit") {
                        delete permission_overrides[capability];
                      } else {
                        permission_overrides[capability] =
                          event.target.value as PermissionDecision;
                      }
                      void backend
                        .saveWorkspacePermissions(
                          workspace.id,
                          permission_overrides
                        )
                        .then(async () => {
                          setStatus(
                            "Workspace override saved. Active runs keep their existing snapshot."
                          );
                          await refresh();
                        })
                        .catch((error) =>
                          setStatus(
                            error instanceof Error ? error.message : String(error)
                          )
                        );
                    }}
                  >
                    <option value="inherit">Inherit</option>
                    <option value="allow">Allow</option>
                    <option value="ask">Ask</option>
                    <option value="deny">Deny</option>
                  </select>
                </label>
              ))}
            </div>
          </details>
        </article>
      ))}
      {status && <p className="inline-status">{status}</p>}
    </div>
  );
}

function PermissionRow({
  label,
  value,
  unavailable = false,
  onChange,
}: {
  label: string;
  value: PermissionDecision;
  unavailable?: boolean;
  onChange: (value: PermissionDecision) => void;
}) {
  return (
    <label className="permission-row">
      <span>{label}{unavailable ? " · unavailable" : ""}</span>
      <select
        disabled={unavailable}
        value={value}
        onChange={(event) => onChange(event.target.value as PermissionDecision)}
      >
        <option value="allow">Allow</option>
        <option value="ask">Ask</option>
        <option value="deny">Deny</option>
      </select>
    </label>
  );
}

/** Per-kind defaults for the "add search profile" form. */
const SEARCH_KIND_DEFAULTS: Record<SearchProfileKind, { name: string; baseUrl: string }> = {
  tavily: { name: "Tavily", baseUrl: "https://api.tavily.com" },
  searxng: { name: "Local SearXNG", baseUrl: "http://127.0.0.1:8080" },
  perplexica: { name: "Perplexica", baseUrl: "http://127.0.0.1:3000" },
  duckduckgo: { name: "DuckDuckGo", baseUrl: "https://html.duckduckgo.com" },
};

const SEARCH_KIND_BADGE: Record<SearchProfileKind, string> = {
  tavily: "TV",
  searxng: "SX",
  perplexica: "PX",
  duckduckgo: "DG",
};

function ResearchSettings({ bootstrap, refresh, draft, setDraft, onDeactivate }: DraftProps & { bootstrap: Bootstrap; refresh: () => Promise<void>; onDeactivate: (profileId: string) => Promise<void> }) {
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<SearchProfileKind>("tavily");
  const [name, setName] = useState("Tavily");
  const [baseUrl, setBaseUrl] = useState("https://api.tavily.com");
  const [apiKey, setApiKey] = useState("");
  const [maxResults, setMaxResults] = useState(10);
  const [timeoutSeconds, setTimeoutSeconds] = useState(20);
  const [chatProvider, setChatProvider] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [status, setStatus] = useState<Record<string, string>>({});
  const keyRequired = kind === "tavily";

  function selectProfile(profile: SearchProfile | null) {
    setDraft({
      ...draft,
      research: {
        ...draft.research,
        selected_search_profile_id: profile?.id ?? null,
        search_backend: profile?.kind ?? "disabled",
        searxng_base_url: profile?.kind === "searxng" ? profile.base_url : null,
      },
    });
  }

  async function add() {
    try {
      const created = await backend.createSearchProfile({
        name,
        kind,
        base_url: baseUrl,
        max_results: maxResults,
        timeout_seconds: timeoutSeconds,
        ...(keyRequired && apiKey.trim() ? { api_key: apiKey.trim() } : {}),
        ...(kind === "perplexica" && chatProvider.trim() && chatModel.trim()
          ? { chat_provider: chatProvider.trim(), chat_model: chatModel.trim() }
          : {}),
      });
      setApiKey("");
      setAdding(false);
      if (await test(created)) selectProfile(created);
    } catch (error) {
      setStatus((value) => ({ ...value, new: error instanceof Error ? error.message : String(error) }));
    }
  }

  async function test(profile: SearchProfile): Promise<boolean> {
    setStatus((value) => ({ ...value, [profile.id]: "Checking…" }));
    try {
      const result = await backend.testSearchProfile(profile.id);
      setStatus((value) => ({ ...value, [profile.id]: `${result.message} ${result.result_count} result(s).` }));
      return result.ok;
    } catch (error) {
      setStatus((value) => ({ ...value, [profile.id]: error instanceof Error ? error.message : String(error) }));
      return false;
    } finally {
      await refresh();
    }
  }

  async function remove(profile: SearchProfile) {
    try {
      await backend.deleteSearchProfile(profile.id);
      if (draft.research.selected_search_profile_id === profile.id) selectProfile(null);
      await onDeactivate(profile.id);
    } catch (error) {
      setStatus((value) => ({ ...value, [profile.id]: error instanceof Error ? error.message : String(error) }));
    }
  }

  async function toggle(profile: SearchProfile) {
    try {
      const updated = await backend.updateSearchProfile(profile.id, { enabled: !profile.enabled });
      if (!updated.enabled && draft.research.selected_search_profile_id === profile.id) selectProfile(null);
      if (!updated.enabled) await onDeactivate(profile.id);
      else await refresh();
    } catch (error) {
      setStatus((value) => ({ ...value, [profile.id]: error instanceof Error ? error.message : String(error) }));
    }
  }

  const profiles = bootstrap.search_profiles ?? [];
  return <div className="settings-stack">
    <article className={`settings-card ${draft.research.selected_search_profile_id === null ? "selected" : ""}`}>
      <div className="settings-card-main"><input type="radio" name="search-profile" checked={draft.research.selected_search_profile_id === null} onChange={() => selectProfile(null)} /><span className="provider-badge">AI</span><div><strong>No search service</strong><small>{draft.research.fallback_enabled ? "The built-in DuckDuckGo fallback below still runs, so research keeps searching the web. Turn the fallback off to answer from model knowledge alone." : "Research answers from model knowledge, labels what is unverified, and never fabricates citations."}</small></div></div>
    </article>
    {profiles.map((profile) => <article className={`settings-card ${draft.research.selected_search_profile_id === profile.id ? "selected" : ""}`} key={profile.id}>
      <div className="settings-card-main"><input type="radio" name="search-profile" disabled={!profile.enabled || (profile.kind === "tavily" && !profile.api_key_configured)} checked={draft.research.selected_search_profile_id === profile.id} onChange={() => selectProfile(profile)} /><span className="provider-badge">{SEARCH_KIND_BADGE[profile.kind] ?? "??"}</span><div><strong>{profile.name}</strong><code>{profile.kind} · {profile.max_results} results · {profile.timeout_seconds}s</code><small>{profile.base_url}</small></div></div>
      <div className="settings-card-meta"><span className={`health-pill ${profile.last_health}`}>{profile.last_health}</span><span>{profile.kind !== "tavily" ? "No key required" : profile.api_key_configured ? "Key stored" : "No key"}</span><span>{profile.enabled ? "Enabled" : "Disabled"}</span></div>
      <div className="card-actions"><button onClick={() => void test(profile)}>Test</button><button onClick={() => void toggle(profile)}>{profile.enabled ? "Disable" : "Enable"}</button><button className="danger-link" onClick={() => void remove(profile)}>Remove</button></div>
      {(status[profile.id] || profile.last_error) && <p className={`inline-status ${profile.last_health === "unhealthy" ? "error" : ""}`}>{status[profile.id] || profile.last_error}</p>}
    </article>)}
    {adding ? <article className="settings-card form-card">
      <SelectRow label="Search service" value={kind} options={["tavily", "perplexica", "searxng", "duckduckgo"]} onChange={(value) => { const next = value as SearchProfileKind; setKind(next); setApiKey(""); setChatProvider(""); setChatModel(""); setName(SEARCH_KIND_DEFAULTS[next].name); setBaseUrl(SEARCH_KIND_DEFAULTS[next].baseUrl); }} />
      <p className="settings-hint">{kind === "perplexica" ? "Perplexica is self-hosted and returns a synthesized answer with cited sources. Point this at your instance (localhost is expected); its own provider keys stay in Perplexica." : kind === "duckduckgo" ? "The built-in no-key fallback. Best effort — DuckDuckGo may rate-limit automated queries, so prefer Tavily or Perplexica as the primary." : kind === "searxng" ? "A trusted SearXNG instance you host. No API key is sent." : "Tavily's hosted search API. Requires an API key, stored in the OS credential store."}</p>
      <TextRow label="Profile name" value={name} onChange={setName} />
      <TextRow label="Base URL" value={baseUrl} onChange={setBaseUrl} mono readOnly={kind === "tavily" || kind === "duckduckgo"} />
      {keyRequired && <label className="setting-row"><span>API key</span><input type="password" autoComplete="new-password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} /></label>}
      {kind === "perplexica" && <><TextRow label="Chat provider id (optional)" value={chatProvider} onChange={setChatProvider} mono /><TextRow label="Chat model key (optional)" value={chatModel} onChange={setChatModel} mono /></>}
      <NumberRow label="Maximum results" value={maxResults} min={1} max={100} onChange={setMaxResults} />
      <NumberRow label="Timeout (seconds)" value={timeoutSeconds} min={1} max={120} onChange={setTimeoutSeconds} />
      <div className="button-row"><button className="quiet-action" onClick={() => { setAdding(false); setApiKey(""); }}>Cancel</button><button className="primary-action" disabled={!name.trim() || !baseUrl.trim() || (keyRequired && !apiKey.trim()) || maxResults < 1 || maxResults > 100 || timeoutSeconds < 1 || timeoutSeconds > 120} onClick={() => void add()}>Add & test search profile</button></div>
      {status.new && <p className="inline-status error">{status.new}</p>}
    </article> : <button className="add-card" onClick={() => setAdding(true)}>＋ Add search profile</button>}
    <ToggleRow label="Fall back to built-in DuckDuckGo search" checked={draft.research.fallback_enabled} onChange={(fallback_enabled) => setDraft({ ...draft, research: { ...draft.research, fallback_enabled } })} />
    <p className="settings-hint">When the selected profile is unavailable — or none is configured — research keeps working through the built-in no-key DuckDuckGo adapter, and the run reports which provider actually answered.</p>
    <NumberRow label="Fallback cooldown (seconds)" value={draft.research.fallback_cooldown_seconds} min={10} max={3600} onChange={(fallback_cooldown_seconds) => setDraft({ ...draft, research: { ...draft.research, fallback_cooldown_seconds } })} />
    <NumberRow label="Maximum sources per run" value={draft.research.max_sources} min={1} max={200} onChange={(max_sources) => setDraft({ ...draft, research: { ...draft.research, max_sources } })} />
    <NumberRow label="Fetch timeout (seconds)" value={draft.research.fetch_timeout_seconds} min={1} max={120} onChange={(fetch_timeout_seconds) => setDraft({ ...draft, research: { ...draft.research, fetch_timeout_seconds } })} />
    <div className="safety-callout"><strong>Provenance boundary</strong><p>Private and metadata addresses are blocked for hosted services, redirects are revalidated, downloads are bounded, and notes must cite fetched source excerpts. A provider's synthesized answer is treated as a lead to verify, never as evidence.</p></div>
  </div>;
}

/** graphify code-knowledge-graph integration for coding workspaces. */
function CodeGraphSettings({ draft, setDraft }: DraftProps) {
  return <div className="settings-stack">
    <ToggleRow label="Enable the code knowledge graph" checked={draft.code_graph.enabled} onChange={(enabled) => setDraft({ ...draft, code_graph: { ...draft.code_graph, enabled } })} />
    <p className="settings-hint">open Friday indexes an attached coding workspace with the external <code>graphify</code> CLI (<code>pip install graphifyy</code>) so the agent can answer structural questions — what calls what, what breaks if this changes — instead of grepping repeatedly. Indexing is local AST parsing only: builds run with credentials stripped from the environment, so nothing is sent to a model.</p>
    <TextRow label="graphify binary path (optional)" value={draft.code_graph.binary_path ?? ""} onChange={(value) => setDraft({ ...draft, code_graph: { ...draft.code_graph, binary_path: value.trim() ? value : null } })} mono />
    <ToggleRow label="Build automatically when a workspace is attached" checked={draft.code_graph.auto_build} onChange={(auto_build) => setDraft({ ...draft, code_graph: { ...draft.code_graph, auto_build } })} />
    <ToggleRow label="Update automatically after file edits" checked={draft.code_graph.auto_update} onChange={(auto_update) => setDraft({ ...draft, code_graph: { ...draft.code_graph, auto_update } })} />
    <NumberRow label="Update debounce (seconds)" value={draft.code_graph.update_debounce_seconds} min={5} max={600} onChange={(update_debounce_seconds) => setDraft({ ...draft, code_graph: { ...draft.code_graph, update_debounce_seconds } })} />
    <NumberRow label="Build timeout (seconds)" value={draft.code_graph.build_timeout_seconds} min={30} max={3600} onChange={(build_timeout_seconds) => setDraft({ ...draft, code_graph: { ...draft.code_graph, build_timeout_seconds } })} />
    <div className="safety-callout"><strong>Where the graph lives</strong><p>Each workspace keeps its graph in its own <code>graphify-out/</code> directory, which is graphify&apos;s convention. Add that directory to the repository&apos;s .gitignore — open Friday never edits your files to do it.</p></div>
  </div>;
}
function LimitSettings({ draft, setDraft }: DraftProps) { return <div className="settings-stack"><NumberRow label="Maximum agent turns" value={draft.agent.max_turns} min={1} max={200} onChange={(max_turns) => setDraft({ ...draft, agent: { ...draft.agent, max_turns } })} /><NumberRow label="Context window" value={draft.agent.context_window} min={1024} max={10_000_000} onChange={(context_window) => setDraft({ ...draft, agent: { ...draft.agent, context_window } })} /><NumberRow label="Maximum output tokens" value={draft.agent.max_output_tokens} min={1} max={1_000_000} onChange={(max_output_tokens) => setDraft({ ...draft, agent: { ...draft.agent, max_output_tokens } })} /><NumberRow label="Provider retries" value={draft.agent.retry_count} min={0} max={10} onChange={(retry_count) => setDraft({ ...draft, agent: { ...draft.agent, retry_count } })} /></div>; }
function PrivacySettings({ draft, setDraft }: DraftProps) {
  const [apiKey, setApiKey] = useState("");
  const [memoryStatus, setMemoryStatus] = useState("");

  async function saveKey(clear = false) {
    try {
      const settings = await backend.saveMemorySecret(apiKey.trim(), clear);
      setApiKey("");
      setDraft({ ...draft, memory: { ...draft.memory, api_key_configured: settings.memory.api_key_configured } });
      setMemoryStatus(clear ? "Qdrant API key removed." : "Qdrant API key stored.");
    } catch (error) {
      setMemoryStatus(error instanceof Error ? error.message : String(error));
    }
  }

  async function testConnection() {
    setMemoryStatus("Testing Qdrant and FastEmbed…");
    try {
      const result = await backend.testMemory();
      setMemoryStatus(result.healthy ? `Connected to ${result.url ?? "Qdrant"}.` : result.error ?? "Qdrant is unavailable.");
    } catch (error) {
      setMemoryStatus(error instanceof Error ? error.message : String(error));
    }
  }

  return <div className="settings-stack">
    <ToggleRow label="Retain conversation history" checked={draft.privacy.retain_history} onChange={(retain_history) => setDraft({ ...draft, privacy: { ...draft.privacy, retain_history } })} />
    <NumberRow label="History retention (days)" value={draft.privacy.history_retention_days} min={1} max={3650} onChange={(history_retention_days) => setDraft({ ...draft, privacy: { ...draft.privacy, history_retention_days } })} />
    <ToggleRow label="Write security audit" checked={draft.privacy.audit_enabled} onChange={(audit_enabled) => setDraft({ ...draft, privacy: { ...draft.privacy, audit_enabled } })} />
    <NumberRow label="Audit retention (days)" value={draft.privacy.audit_retention_days} min={1} max={3650} onChange={(audit_retention_days) => setDraft({ ...draft, privacy: { ...draft.privacy, audit_retention_days } })} />
    <div className="settings-subsection">
      <div className="settings-subsection-heading"><div><strong>Qdrant semantic memory</strong><p>Qdrant is the only vector database. Conversation storage remains in SQLite.</p></div><ToggleRow label="Enabled" checked={draft.memory.enabled} onChange={(enabled) => setDraft({ ...draft, memory: { ...draft.memory, enabled } })} /></div>
      <TextRow label="Qdrant URL" value={draft.memory.url} onChange={(url) => setDraft({ ...draft, memory: { ...draft.memory, url } })} mono />
      <TextRow label="Collection prefix" value={draft.memory.collection_prefix} onChange={(collection_prefix) => setDraft({ ...draft, memory: { ...draft.memory, collection_prefix } })} mono />
      <TextRow label="FastEmbed model" value={draft.memory.embedding_model} onChange={(embedding_model) => setDraft({ ...draft, memory: { ...draft.memory, embedding_model } })} mono />
      <NumberRow label="Request timeout (seconds)" value={draft.memory.timeout_seconds} min={1} max={120} onChange={(timeout_seconds) => setDraft({ ...draft, memory: { ...draft.memory, timeout_seconds } })} />
      <label className="setting-row"><span>Qdrant API key {draft.memory.api_key_configured ? "· stored" : "· optional"}</span><input type="password" autoComplete="new-password" value={apiKey} onChange={(event) => setApiKey(event.target.value)} /></label>
      <div className="card-actions"><button disabled={!apiKey.trim()} onClick={() => void saveKey(false)}>Store key</button>{draft.memory.api_key_configured && <button onClick={() => void saveKey(true)}>Remove key</button>}<button disabled={!draft.memory.enabled} onClick={() => void testConnection()}>Test Qdrant</button></div>
      {memoryStatus && <p className="inline-status" role="status">{memoryStatus}</p>}
    </div>
  </div>;
}
/**
 * Theme family and accent: the two palette axes that are independent of both
 * light/dark and of each other.
 *
 * Both paint immediately -- that is what makes the grid a preview -- and both
 * go into the draft so Save persists them. They used to be renderer-local,
 * which is why the sidebar theme toggle silently reverted on the next launch.
 *
 * The swatch strips carry `data-theme-family` themselves. themes.css scopes
 * those rules with a bare attribute selector rather than `html[...]` so a
 * nested strip resolves to that family's own tokens; scoped to `html` the
 * rules could never match and every preview looked identical.
 */
function ThemePalettePicker({ draft, setDraft }: DraftProps) {
  const setFamily = useTheme((state) => state.setFamily);
  const setAccent = useTheme((state) => state.setAccent);
  const family = draft.appearance.theme_family;
  const accent = draft.appearance.accent;

  return (
    <>
      <div className="settings-subsection">
        <div className="settings-subsection-heading">
          <div><strong>Theme family</strong><p>Applies to both light and dark; the accent stays independent.</p></div>
        </div>
        <div className="theme-family-grid">
          {THEME_FAMILIES.map((item) => (
            <button
              type="button"
              key={item.id}
              className={`theme-family-card ${family === item.id ? "active" : ""}`}
              aria-pressed={family === item.id}
              onClick={() => {
                setFamily(item.id);
                setDraft({ ...draft, appearance: { ...draft.appearance, theme_family: item.id } });
              }}
            >
              <span className="theme-family-swatches" data-theme-family={item.id} aria-hidden>
                <i style={{ background: "var(--surface-raised)" }} />
                <i style={{ background: "var(--surface-subtle)" }} />
                <i style={{ background: "var(--accent)" }} />
                <i style={{ background: "var(--text-soft)" }} />
              </span>
              <strong>{item.label}</strong>
              <small>{item.blurb}</small>
            </button>
          ))}
        </div>
      </div>

      <div className="settings-subsection">
        <div className="settings-subsection-heading">
          <div><strong>Accent</strong><p>The interactive hue: buttons, links, focus rings, and selection.</p></div>
        </div>
        <div className="accent-grid">
          {THEME_ACCENTS.map((item) => (
            <button
              type="button"
              key={item.id}
              className={`accent-card ${accent === item.id ? "active" : ""}`}
              aria-pressed={accent === item.id}
              onClick={() => {
                setAccent(item.id);
                setDraft({ ...draft, appearance: { ...draft.appearance, accent: item.id } });
              }}
            >
              <span
                className="accent-swatch"
                data-theme-family={family}
                data-accent={item.id === "default" ? undefined : item.id}
                aria-hidden
              />
              {item.label}
            </button>
          ))}
        </div>
      </div>
    </>
  );
}

function AppearanceSettings({ draft, setDraft }: DraftProps) {
  function setShortcut(action: ShortcutAction, value: string) {
    setDraft({
      ...draft,
      keyboard_shortcuts: {
        ...draft.keyboard_shortcuts,
        [action]: value,
      },
    });
  }

  return <div className="settings-stack">
    <SelectRow label="Theme" value={draft.appearance.theme} options={["system", "light", "dark"]} onChange={(theme) => setDraft({ ...draft, appearance: { ...draft.appearance, theme: theme as AppSettings["appearance"]["theme"] } })} />
    <ThemePalettePicker draft={draft} setDraft={setDraft} />
    <NumberRow label="Interface scale" value={draft.appearance.font_scale} min={0.75} max={2} step={0.05} onChange={(font_scale) => setDraft({ ...draft, appearance: { ...draft.appearance, font_scale } })} />
    <ToggleRow label="Reduce motion" checked={draft.appearance.reduced_motion} onChange={(reduced_motion) => setDraft({ ...draft, appearance: { ...draft.appearance, reduced_motion } })} />
    <div className="settings-subsection">
      <div className="settings-subsection-heading">
        <div><strong>Keyboard shortcuts</strong><p>Use Mod for Ctrl on Windows/Linux and Command on macOS.</p></div>
        <button type="button" onClick={() => setDraft({ ...draft, keyboard_shortcuts: {} })}>Reset defaults</button>
      </div>
      {SHORTCUT_DEFINITIONS.map((item) => (
        <TextRow
          key={item.action}
          label={item.label}
          value={configuredShortcut(draft.keyboard_shortcuts, item.action)}
          onChange={(value) => setShortcut(item.action, value)}
          mono
        />
      ))}
      <p className="field-help">Message send remains Enter; use Shift+Enter for a new line.</p>
    </div>
  </div>;
}
function DesktopSettings({ bootstrap, draft, setDraft }: DraftProps & { bootstrap: Bootstrap }) {
  const bridge = window.openFridayDesktop;
  const [diagnostics, setDiagnostics] = useState<CodeChatDesktopDiagnostics | null>(null);
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  async function collectDiagnostics() {
    if (!bridge) return;
    setBusy(true);
    setStatus("Collecting diagnostics…");
    try {
      setDiagnostics(await bridge.getDiagnostics());
      setStatus("Diagnostics collected.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function openLogs() {
    if (!bridge) return;
    setBusy(true);
    try {
      await bridge.openLogs();
      setStatus("Opened the backend log location.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  async function restartBackend() {
    if (!bridge) return;
    setBusy(true);
    setStatus("Restarting the local backend…");
    try {
      await bridge.restartBackend();
      setStatus("Local backend restarted.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }

  return <div className="settings-stack">
    <div className="safety-callout"><strong>Credential storage</strong><p>{bootstrap.security.credential_store.replaceAll("_", " ")} · {bootstrap.security.credential_store_durable ? "durable" : "process only"}{bootstrap.security.authenticated_transport ? " · authenticated local transport" : " · development transport"}</p></div>
    <ToggleRow label="Launch on startup" checked={draft.desktop.launch_on_startup} onChange={(launch_on_startup) => setDraft({ ...draft, desktop: { ...draft.desktop, launch_on_startup } })} />
    <ToggleRow label="Restore window and panels" checked={draft.desktop.restore_window} onChange={(restore_window) => setDraft({ ...draft, desktop: { ...draft.desktop, restore_window } })} />
    <ToggleRow label="Open logs when startup fails" checked={draft.desktop.open_logs_on_error} onChange={(open_logs_on_error) => setDraft({ ...draft, desktop: { ...draft.desktop, open_logs_on_error } })} />
    <div className="diagnostic-actions"><button disabled={!bridge || busy} onClick={() => void restartBackend()}>Restart backend</button><button disabled={!bridge || busy} onClick={() => void openLogs()}>Open logs</button><button disabled={!bridge || busy} onClick={() => void collectDiagnostics()}>Collect diagnostics</button></div>
    {status && <p className="inline-status" role="status">{status}</p>}
    {diagnostics && <pre className="diagnostics">{JSON.stringify(diagnostics, null, 2)}</pre>}
    {!bridge && <p className="inline-status">Desktop controls are unavailable in browser development mode.</p>}
  </div>;
}

/**
 * The durable action history. This lives in Settings rather than in the primary
 * navigation: it is a record you consult when something looks wrong, not a
 * surface you work in.
 */
function AuditSettings() {
  const [entries, setEntries] = useState<Record<string, unknown>[] | null>(null);
  const [query, setQuery] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    void backend
      .audit(200)
      .then((value) => {
        if (!cancelled) setEntries(value.entries);
      })
      .catch((reason: unknown) => {
        if (cancelled) return;
        setEntries([]);
        setError(reason instanceof Error ? reason.message : String(reason));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const normalized = query.trim().toLowerCase();
  const filtered = (entries ?? []).filter((item) =>
    normalized ? JSON.stringify(item).toLowerCase().includes(normalized) : true
  );

  return (
    <div className="settings-stack">
      <label className="session-search" style={{ maxWidth: "24rem" }}>
        <Search aria-hidden size={14} />
        <input
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Filter audited actions"
          aria-label="Filter audited actions"
        />
      </label>
      {error && <p className="inline-status error">{error}</p>}
      {entries === null ? (
        <p className="empty-sidebar">Loading audit…</p>
      ) : filtered.length ? (
        <div>
          {filtered.map((item, index) => (
            <div className="audit-entry" key={String(item.ts ?? index)}>
              <strong>{String(item.event ?? "event")}</strong>
              <small>
                {Number(item.ts)
                  ? new Date(Number(item.ts) * 1000).toLocaleString()
                  : "unknown time"}
              </small>
            </div>
          ))}
        </div>
      ) : (
        <p className="empty-sidebar">
          {query ? "No audited actions match this filter." : "No audited actions yet."}
        </p>
      )}
    </div>
  );
}

interface DraftProps { draft: AppSettings; setDraft: (settings: AppSettings) => void; }
function TextRow({ label, value, onChange, mono, secret, readOnly }: { label: string; value: string; onChange: (value: string) => void; mono?: boolean; secret?: boolean; readOnly?: boolean }) { return <label className="setting-row"><span>{label}</span><input className={mono ? "mono" : ""} type={secret ? "password" : "text"} autoComplete={secret ? "new-password" : undefined} value={value} readOnly={readOnly} onChange={(event) => onChange(event.target.value)} /></label>; }
function NumberRow({ label, value, onChange, step = 1, min, max }: { label: string; value: number; onChange: (value: number) => void; step?: number; min?: number; max?: number }) { return <label className="setting-row"><span>{label}</span><input type="number" step={step} min={min} max={max} value={value} onChange={(event) => { const next = Number(event.target.value); if (Number.isFinite(next)) onChange(next); }} /></label>; }
/**
 * `onChange` may return `false` to reject the new value.
 *
 * The <select> has already moved by the time a handler asks the user to
 * confirm, and rejecting changes no state — so nothing re-renders to put it
 * back, and the control would sit there displaying a setting that was never
 * applied. Restoring it by hand is the only way back.
 */
function SelectRow({ label, value, onChange, options }: { label: string; value: string; onChange: (value: string) => void | boolean | Promise<void | boolean>; options: string[] }) {
  return <label className="setting-row"><span>{label}</span><select value={value} onChange={(event) => {
    const element = event.currentTarget;
    const previous = value;
    void Promise.resolve(onChange(element.value)).then((accepted) => {
      if (accepted === false) element.value = previous;
    });
  }}>{options.map((option) => <option value={option} key={option}>{option.replaceAll("_", " ")}</option>)}</select></label>;
}
function ToggleRow({ label, checked, onChange }: { label: string; checked: boolean; onChange: (value: boolean) => void }) { return <label className="toggle-row"><span>{label}</span><input type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} /></label>; }
