import { useState } from "react";
import { backend } from "../../api/client";
import type { Bootstrap, SearchProfile, SearchProfileKind } from "../../api/types";
import { useResearchRun } from "../../store/researchRun";
import { useConfirm } from "../ConfirmDialog";
import { HEALTH_LABEL } from "../../lib/healthLabel";
import { NumberRow, SelectRow, TextRow, ToggleRow, type DraftProps } from "./rows";

/** Search profiles, the zero-config fallback, and the provenance boundary. */
export function ResearchSection({
  bootstrap,
  refresh,
  draft,
  setDraft,
  onDeactivate,
  onSelectProfile,
}: DraftProps & {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
  onDeactivate: (profileId: string) => Promise<void>;
  /**
   * Persist a chosen profile at once. The choice used to live only in the
   * draft, behind a Save button below the fold, so picking a service and
   * closing the drawer quietly kept the old one -- unlike choosing a model,
   * which applies immediately.
   */
  onSelectProfile?: (research: DraftProps["draft"]["research"]) => Promise<void>;
}) {
  const confirm = useConfirm();
  const [adding, setAdding] = useState(false);
  /** What is being worked on, so one press is one request. */
  const [busy, setBusy] = useState<string | null>(null);
  const [kind, setKind] = useState<SearchProfileKind>("tavily");
  const [name, setName] = useState("Tavily");
  const [baseUrl, setBaseUrl] = useState("https://api.tavily.com");
  const [apiKey, setApiKey] = useState("");
  const [maxResults, setMaxResults] = useState(10);
  const [timeoutSeconds, setTimeoutSeconds] = useState(20);
  const [status, setStatus] = useState<Record<string, string>>({});
  const keyRequired = KEYED_KINDS.has(kind);

  /** Point the draft at a profile (or none) without saving it. */
  function applySelection(profile: SearchProfile | null) {
    const research: DraftProps["draft"]["research"] = {
      ...draft.research,
      selected_search_profile_id: profile?.id ?? null,
      search_backend: profile?.kind ?? "disabled",
      searxng_base_url: profile?.kind === "searxng" ? profile.base_url : null,
    };
    setDraft({ ...draft, research });
    return research;
  }

  /** The user's choice of service: applied and saved straight away. */
  function selectProfile(profile: SearchProfile | null) {
    const research = applySelection(profile);
    void onSelectProfile?.(research);
  }

  async function add() {
    setBusy("new");
    setStatus((value) => ({ ...value, new: "" }));
    try {
      const created = await backend.createSearchProfile({
        name,
        kind,
        base_url: baseUrl,
        max_results: maxResults,
        timeout_seconds: timeoutSeconds,
        ...(keyRequired && apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      });
      setApiKey("");
      setAdding(false);
      if (await test(created)) selectProfile(created);
    } catch (error) {
      setStatus((value) => ({
        ...value,
        new: error instanceof Error ? error.message : String(error),
      }));
    } finally {
      setBusy(null);
    }
  }

  async function test(profile: SearchProfile): Promise<boolean> {
    setBusy(profile.id);
    setStatus((value) => ({ ...value, [profile.id]: "Checking…" }));
    try {
      const result = await backend.testSearchProfile(profile.id);
      setStatus((value) => ({
        ...value,
        [profile.id]: result.ok
          ? `${result.message} ${plural(result.result_count, "result")}.`
          : result.message,
      }));
      return result.ok;
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [profile.id]: error instanceof Error ? error.message : String(error),
      }));
      return false;
    } finally {
      setBusy(null);
      await refresh();
    }
  }

  async function remove(profile: SearchProfile) {
    if (
      !(await confirm({
        title: `Remove “${profile.name}”?`,
        body: profile.api_key_configured
          ? "Its API key is deleted with it. To use this service again you add it with the key."
          : "Flow stops searching with it. You can add it again.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      await backend.deleteSearchProfile(profile.id);
      if (draft.research.selected_search_profile_id === profile.id) applySelection(null);
      await onDeactivate(profile.id);
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [profile.id]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function toggle(profile: SearchProfile) {
    try {
      const updated = await backend.updateSearchProfile(profile.id, { enabled: !profile.enabled });
      if (!updated.enabled && draft.research.selected_search_profile_id === profile.id)
        applySelection(null);
      if (!updated.enabled) await onDeactivate(profile.id);
      else await refresh();
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [profile.id]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  const profiles = bootstrap.search_profiles ?? [];
  const research = draft.research;
  const patch = (next: Partial<typeof research>) =>
    setDraft({ ...draft, research: { ...research, ...next } });

  return (
    <div className="settings-stack">
      <article
        className={`settings-card ${research.selected_search_profile_id === null ? "selected" : ""}`}
      >
        <div className="settings-card-main">
          <input
            type="radio"
            name="search-profile"
            aria-label="No search service"
            checked={research.selected_search_profile_id === null}
            onChange={() => selectProfile(null)}
          />
          <span className="provider-badge">AI</span>
          <div>
            <strong>No search service</strong>
            <small>
              {research.fallback_enabled
                ? "The built-in DuckDuckGo fallback below still runs, so Flow keeps searching the web. Turn it off as well and research reads only key-free scholarly sources (OpenAlex, arXiv)."
                : "No web search. Research reads only key-free scholarly sources (OpenAlex, arXiv), and says what it could not check."}
            </small>
          </div>
        </div>
      </article>

      {profiles.map((profile) => (
        <article
          className={`settings-card ${research.selected_search_profile_id === profile.id ? "selected" : ""}`}
          key={profile.id}
        >
          <div className="settings-card-main">
            <input
              type="radio"
              name="search-profile"
              aria-label={`Use ${profile.name}`}
              disabled={
                !profile.enabled || (KEYED_KINDS.has(profile.kind) && !profile.api_key_configured)
              }
              checked={research.selected_search_profile_id === profile.id}
              onChange={() => selectProfile(profile)}
            />
            <span className="provider-badge">{SEARCH_KIND_BADGE[profile.kind] ?? "??"}</span>
            <div>
              <strong>{profile.name}</strong>
              <code>
                {SEARCH_KIND_DEFAULTS[profile.kind]?.name ?? profile.kind} ·{" "}
                {plural(profile.max_results, "result")} · {profile.timeout_seconds} s
              </code>
              <small>{profile.base_url}</small>
            </div>
          </div>
          <div className="settings-card-meta">
            <span className={`health-pill ${profile.last_health}`}>
              {HEALTH_LABEL[profile.last_health]}
            </span>
            <span>
              {!KEYED_KINDS.has(profile.kind)
                ? "No key required"
                : profile.api_key_configured
                  ? "Key stored"
                  : "No key"}
            </span>
            <span>{profile.enabled ? "Enabled" : "Disabled"}</span>
          </div>
          <div className="card-actions">
            <button disabled={busy === profile.id} onClick={() => void test(profile)}>
              Test
            </button>
            <button onClick={() => void toggle(profile)}>
              {profile.enabled ? "Disable" : "Enable"}
            </button>
            <button className="danger-link" onClick={() => void remove(profile)}>
              Remove
            </button>
          </div>
          {(status[profile.id] || profile.last_error) && (
            <p
              className={`inline-status ${profile.last_health === "unhealthy" ? "error" : ""}`}
              role="status"
            >
              {status[profile.id] || profile.last_error}
            </p>
          )}
        </article>
      ))}

      {adding ? (
        <article className="settings-card form-card">
          <SelectRow
            label="Search service"
            value={kind}
            options={["tavily", "exa", "brave", "searxng", "duckduckgo"]}
            labels={{
              tavily: "Tavily",
              exa: "Exa",
              brave: "Brave Search",
              searxng: "SearXNG (your own server)",
              duckduckgo: "DuckDuckGo (no key)",
            }}
            onChange={(value) => {
              const next = value as SearchProfileKind;
              setKind(next);
              setApiKey("");
              setName(SEARCH_KIND_DEFAULTS[next].name);
              setBaseUrl(SEARCH_KIND_DEFAULTS[next].baseUrl);
            }}
          />
          <p className="settings-hint">{SEARCH_KIND_HINT[kind]}</p>
          <TextRow label="Profile name" value={name} onChange={setName} />
          <TextRow
            label="Base URL"
            value={baseUrl}
            onChange={setBaseUrl}
            mono
            readOnly={KEYED_KINDS.has(kind) || kind === "duckduckgo"}
          />
          {keyRequired && (
            <label className="setting-row">
              <span>API key</span>
              <input
                type="password"
                autoComplete="new-password"
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
              />
            </label>
          )}
          <NumberRow
            label="Maximum results"
            value={maxResults}
            min={1}
            max={100}
            onChange={setMaxResults}
          />
          <NumberRow
            label="Timeout (seconds)"
            value={timeoutSeconds}
            min={1}
            max={120}
            onChange={setTimeoutSeconds}
          />
          <div className="button-row">
            <button
              className="quiet-action"
              onClick={() => {
                setAdding(false);
                setApiKey("");
              }}
            >
              Cancel
            </button>
            <button
              className="primary-action"
              disabled={
                busy === "new" || !name.trim() || !baseUrl.trim() || (keyRequired && !apiKey.trim())
              }
              onClick={() => void add()}
            >
              {busy === "new" ? "Adding…" : "Add & test search profile"}
            </button>
          </div>
          {status.new && (
            <p className="inline-status error" role="alert">
              {status.new}
            </p>
          )}
        </article>
      ) : (
        <button className="add-card" onClick={() => setAdding(true)}>
          ＋ Add search profile
        </button>
      )}

      <h4 className="settings-subhead">Web search</h4>
      <SelectRow
        label="Web search"
        value={research.web_search}
        options={["off", "ask", "auto"]}
        labels={{ off: "Off", ask: "Ask before each search", auto: "Automatic" }}
        onChange={(value) =>
          patch({ web_search: value as DraftProps["draft"]["research"]["web_search"] })
        }
      />
      <p className="settings-hint">
        The same choice as Web search in the ＋ menu of the message box, for Work, research and
        Code. Ask shows each search before it runs, and in Research each round of searches. Off
        answers from the model and your own files.
      </p>

      <h4 className="settings-subhead">Research runs</h4>
      <SelectRow
        label="Default mode"
        value={research.default_preset}
        options={["standard", "deep"]}
        labels={{ standard: "Standard · moderate research", deep: "Deep · in-depth report" }}
        onChange={(value) => {
          patch({ default_preset: value as DraftProps["draft"]["research"]["default_preset"] });
          // The message box shows the new default from now on.
          useResearchRun.getState().followDefaults();
        }}
      />
      <p className="settings-hint">
        Standard searches, reads the best sources in full and answers with citations. Deep plans the
        question, searches in rounds until the gaps are filled and writes a cited report. Pick the
        mode and format for one question from Research in the ＋ menu of the message box.
      </p>
      <NumberRow
        label="Spend cap per run (US$, API models)"
        value={research.max_cost_usd}
        step={0.05}
        min={0}
        max={50}
        onChange={(max_cost_usd) => patch({ max_cost_usd })}
      />
      <p className="settings-hint">
        A run on an API model stops starting new model calls once it has spent this much. A Standard
        run never spends more than $0.50 and a Deep one never more than $2, even with a higher cap
        here. Web search is capped too: at most 6 Tavily credits for a Standard run and 40 for a
        Deep one. Local models cost nothing and have no cap.
      </p>
      <SelectRow
        label="Model for research workers"
        value={research.worker_provider_id ?? ""}
        options={["", ...bootstrap.providers.filter((p) => p.enabled).map((p) => p.id)]}
        labels={Object.fromEntries([
          ["", "Same as the task's model"],
          ...bootstrap.providers.map((p) => [p.id, `${p.name} · ${p.model}`]),
        ])}
        onChange={(value) => patch({ worker_provider_id: value || null })}
      />
      <p className="settings-hint">
        This model routes the question, picks the evidence and writes Standard answers; the
        task&apos;s own model plans and reviews Deep runs. A faster model here keeps runs on time.
      </p>
      <ToggleRow
        label="Fall back to built-in DuckDuckGo search"
        checked={research.fallback_enabled}
        onChange={(fallback_enabled) => patch({ fallback_enabled })}
      />
      <p className="settings-hint">
        When the chosen service does not answer, or none is chosen, Flow searches DuckDuckGo, which
        needs no key, and the run says which service answered.
      </p>
      <NumberRow
        label="Fallback cooldown (seconds)"
        value={research.fallback_cooldown_seconds}
        min={10}
        max={3600}
        onChange={(fallback_cooldown_seconds) => patch({ fallback_cooldown_seconds })}
      />
      <NumberRow
        label="Maximum sources per run"
        value={research.max_sources}
        min={1}
        max={200}
        onChange={(max_sources) => patch({ max_sources })}
      />
      <NumberRow
        label="Fetch timeout (seconds)"
        value={research.fetch_timeout_seconds}
        min={1}
        max={120}
        onChange={(fetch_timeout_seconds) => patch({ fetch_timeout_seconds })}
      />
      <div className="safety-callout">
        <strong>How sources are kept honest</strong>
        <p>
          Flow never opens addresses inside your network for a page it found, and limits how much it
          downloads. A report cites passages from pages it read: a search result is a lead to
          follow, never evidence on its own.
        </p>
      </div>
    </div>
  );
}

function plural(count: number, one: string): string {
  return `${count} ${one}${count === 1 ? "" : "s"}`;
}

const KEYED_KINDS = new Set<SearchProfileKind>(["tavily", "exa", "brave"]);

const SEARCH_KIND_DEFAULTS: Record<SearchProfileKind, { name: string; baseUrl: string }> = {
  tavily: { name: "Tavily", baseUrl: "https://api.tavily.com" },
  exa: { name: "Exa", baseUrl: "https://api.exa.ai" },
  brave: { name: "Brave Search", baseUrl: "https://api.search.brave.com" },
  searxng: { name: "Local SearXNG", baseUrl: "http://127.0.0.1:8080" },
  duckduckgo: { name: "DuckDuckGo", baseUrl: "https://html.duckduckgo.com" },
};

/** What each service is and what it needs, shown while adding a profile. */
const SEARCH_KIND_HINT: Record<SearchProfileKind, string> = {
  tavily:
    "Tavily's search service. Needs an API key, kept in your computer's credential store and sent only to api.tavily.com.",
  exa: "Exa's search service, which returns page text with each result. Needs an API key, kept in your computer's credential store and sent only to api.exa.ai.",
  brave:
    "Brave's own web index. Needs a Search API key, kept in your computer's credential store and sent only to api.search.brave.com.",
  searxng: "A trusted SearXNG instance you host. No API key is sent.",
  duckduckgo:
    "The built-in no-key fallback. Best effort — DuckDuckGo may rate-limit automated queries, so prefer Tavily, Exa or Brave as the primary.",
};

const SEARCH_KIND_BADGE: Record<SearchProfileKind, string> = {
  tavily: "TV",
  exa: "EX",
  brave: "BR",
  searxng: "SX",
  duckduckgo: "DG",
};
