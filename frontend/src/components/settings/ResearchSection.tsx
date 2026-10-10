import { useState } from "react";
import { backend } from "../../api/client";
import type { Bootstrap, SearchProfile, SearchProfileKind, SearchSource } from "../../api/types";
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
  const [adding, setAdding] = useState(false);
  const [kind, setKind] = useState<SearchProfileKind>("tavily");
  const [name, setName] = useState("Tavily");
  const [baseUrl, setBaseUrl] = useState("https://api.tavily.com");
  const [apiKey, setApiKey] = useState("");
  const [maxResults, setMaxResults] = useState(10);
  const [timeoutSeconds, setTimeoutSeconds] = useState(20);
  const [chatProvider, setChatProvider] = useState("");
  const [chatModel, setChatModel] = useState("");
  const [sources, setSources] = useState<SearchSource[]>(["web"]);
  const [systemInstructions, setSystemInstructions] = useState("");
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
        // Only sent for the provider that has a corpus concept: the others
        // would be storing a setting that can never take effect.
        ...(kind === "perplexica" ? { sources } : {}),
        ...(kind === "perplexica" && systemInstructions.trim()
          ? { system_instructions: systemInstructions.trim() }
          : {}),
      });
      setApiKey("");
      setAdding(false);
      if (await test(created)) selectProfile(created);
    } catch (error) {
      setStatus((value) => ({
        ...value,
        new: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function test(profile: SearchProfile): Promise<boolean> {
    setStatus((value) => ({ ...value, [profile.id]: "Checking…" }));
    try {
      const result = await backend.testSearchProfile(profile.id);
      setStatus((value) => ({
        ...value,
        [profile.id]: `${result.message} ${result.result_count} result(s).`,
      }));
      return result.ok;
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [profile.id]: error instanceof Error ? error.message : String(error),
      }));
      return false;
    } finally {
      await refresh();
    }
  }

  async function remove(profile: SearchProfile) {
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
                ? "The built-in DuckDuckGo fallback below still runs, so research keeps searching the web. Turn the fallback off to answer from model knowledge alone."
                : "Research answers from model knowledge, labels what is unverified, and never fabricates citations."}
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
                {profile.kind} · {profile.max_results} results · {profile.timeout_seconds}s
              </code>
              <small>{profile.base_url}</small>
            </div>
          </div>
          <div className="settings-card-meta">
            <span className={`health-pill ${profile.last_health}`}>{profile.last_health}</span>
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
            <button onClick={() => void test(profile)}>Test</button>
            <button onClick={() => void toggle(profile)}>
              {profile.enabled ? "Disable" : "Enable"}
            </button>
            <button className="danger-link" onClick={() => void remove(profile)}>
              Remove
            </button>
          </div>
          {(status[profile.id] || profile.last_error) && (
            <p className={`inline-status ${profile.last_health === "unhealthy" ? "error" : ""}`}>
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
            options={["tavily", "exa", "brave", "perplexica", "searxng", "duckduckgo"]}
            onChange={(value) => {
              const next = value as SearchProfileKind;
              setKind(next);
              setApiKey("");
              setChatProvider("");
              setChatModel("");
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
          {kind === "perplexica" && (
            <>
              <TextRow
                label="Chat provider id (optional)"
                value={chatProvider}
                onChange={setChatProvider}
                mono
              />
              <TextRow
                label="Chat model key (optional)"
                value={chatModel}
                onChange={setChatModel}
                mono
              />
              <fieldset className="source-scope">
                <legend>Search these sources</legend>
                <p className="settings-hint">
                  Restrict what Perplexica draws on. Academic reaches peer-reviewed work;
                  discussions reaches community threads. At least one is required.
                </p>
                {(["web", "academic", "discussions"] as SearchSource[]).map((source) => {
                  const checked = sources.includes(source);
                  return (
                    <label key={source}>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() =>
                          setSources((current) => {
                            const next = checked
                              ? current.filter((item) => item !== source)
                              : [...current, source];
                            // Clearing the last one is not "search everything";
                            // Perplexica rejects an empty list outright.
                            return next.length ? next : current;
                          })
                        }
                      />
                      {source}
                    </label>
                  );
                })}
              </fieldset>
              <label className="settings-field">
                <span>Answering instructions (optional)</span>
                <textarea
                  rows={3}
                  value={systemInstructions}
                  placeholder="e.g. Answer as an analyst. Separate verified evidence from inference, and say what is unresolved."
                  onChange={(event) => setSystemInstructions(event.target.value)}
                />
              </label>
            </>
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
                !name.trim() ||
                !baseUrl.trim() ||
                (keyRequired && !apiKey.trim()) ||
                maxResults < 1 ||
                maxResults > 100 ||
                timeoutSeconds < 1 ||
                timeoutSeconds > 120
              }
              onClick={() => void add()}
            >
              Add &amp; test search profile
            </button>
          </div>
          {status.new && <p className="inline-status error">{status.new}</p>}
        </article>
      ) : (
        <button className="add-card" onClick={() => setAdding(true)}>
          ＋ Add search profile
        </button>
      )}

      <h4 className="settings-subhead">Research runs</h4>
      <SelectRow
        label="Default depth"
        value={research.default_preset}
        options={["quick", "standard", "deep"]}
        labels={{ quick: "Quick", standard: "Standard", deep: "Deep" }}
        onChange={(value) =>
          patch({ default_preset: value as DraftProps["draft"]["research"]["default_preset"] })
        }
      />
      <ToggleRow
        label="Show the plan for approval before research starts"
        checked={research.review_plan}
        onChange={(review_plan) => patch({ review_plan })}
      />
      <ToggleRow
        label="Ask clarifying questions when a question is ambiguous"
        checked={research.clarify}
        onChange={(clarify) => patch({ clarify })}
      />
      <p className="settings-hint">
        Quick runs never pause: they skip both. Standard and Deep runs pause for the plan when this
        is on; you can edit the sub-questions before the workers start.
      </p>
      <SelectRow
        label="Model for research workers"
        value={research.worker_provider_id ?? ""}
        options={["", ...bootstrap.providers.filter((p) => p.enabled).map((p) => p.id)]}
        labels={Object.fromEntries([
          ["", "Same as the conversation"],
          ...bootstrap.providers.map((p) => [p.id, `${p.name} · ${p.model}`]),
        ])}
        onChange={(value) => patch({ worker_provider_id: value || null })}
      />
      <p className="settings-hint">
        Workers run in parallel and read many pages; a cheaper model here keeps cost down while the
        conversation&apos;s model plans, writes and checks the report.
      </p>
      <ToggleRow
        label="Fall back to built-in DuckDuckGo search"
        checked={research.fallback_enabled}
        onChange={(fallback_enabled) => patch({ fallback_enabled })}
      />
      <p className="settings-hint">
        When the selected profile is unavailable — or none is configured — research keeps working
        through the built-in no-key DuckDuckGo adapter, and the run reports which provider actually
        answered.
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
        <strong>Provenance boundary</strong>
        <p>
          Private and metadata addresses are blocked for hosted services, redirects are revalidated,
          downloads are bounded, and notes must cite fetched source excerpts. A provider&apos;s
          synthesized answer is treated as a lead to verify, never as evidence.
        </p>
      </div>
    </div>
  );
}

const KEYED_KINDS = new Set<SearchProfileKind>(["tavily", "exa", "brave"]);

const SEARCH_KIND_DEFAULTS: Record<SearchProfileKind, { name: string; baseUrl: string }> = {
  tavily: { name: "Tavily", baseUrl: "https://api.tavily.com" },
  exa: { name: "Exa", baseUrl: "https://api.exa.ai" },
  brave: { name: "Brave Search", baseUrl: "https://api.search.brave.com" },
  searxng: { name: "Local SearXNG", baseUrl: "http://127.0.0.1:8080" },
  perplexica: { name: "Perplexica", baseUrl: "http://127.0.0.1:3000" },
  duckduckgo: { name: "DuckDuckGo", baseUrl: "https://html.duckduckgo.com" },
};

/** What each service is and what it needs, shown while adding a profile. */
const SEARCH_KIND_HINT: Record<SearchProfileKind, string> = {
  tavily: "Tavily's hosted search API. Requires an API key, stored in the OS credential store.",
  exa: "Exa's search API, which returns page text with each result. Requires an API key, stored in the OS credential store and sent only to api.exa.ai.",
  brave:
    "Brave's independent web index. Requires a Search API key, stored in the OS credential store and sent only to api.search.brave.com.",
  perplexica:
    "Perplexica is self-hosted and returns a synthesized answer with cited sources. Point this at your instance (localhost is expected); its own provider keys stay in Perplexica.",
  searxng: "A trusted SearXNG instance you host. No API key is sent.",
  duckduckgo:
    "The built-in no-key fallback. Best effort — DuckDuckGo may rate-limit automated queries, so prefer Tavily or Perplexica as the primary.",
};

const SEARCH_KIND_BADGE: Record<SearchProfileKind, string> = {
  tavily: "TV",
  exa: "EX",
  brave: "BR",
  searxng: "SX",
  perplexica: "PX",
  duckduckgo: "DG",
};
