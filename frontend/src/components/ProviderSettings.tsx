import { useEffect, useRef, useState } from "react";
import { backend } from "../api/client";
import type {
  Bootstrap,
  ModelInfo,
  ProviderCapabilities,
  OperationRecord,
  ProviderKind,
  ProviderProfile,
  ReasoningOptions,
} from "../api/types";
import { providerNeedsApiKey, providerPresets, providerTemplates } from "../providers";
import { useConfirm } from "./ConfirmDialog";
import { ModelControls, unknownCapabilities } from "./ModelControls";

interface Props {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
  onSelect: (id: string) => Promise<void>;
  onRuntimeChange: () => void;
}

/**
 * What to do about a failed connection test.
 *
 * The backend now returns ProviderError.code alongside the message. Prose alone
 * could not be acted on: "daemon not running", "model not pulled" and "key
 * rejected" all arrived as a sentence the UI had to substring-match, so it
 * matched none of them and showed the raw text for every failure.
 */
const TEST_FAILURE_HINTS: Record<string, string> = {
  provider_configuration_error: "Check the model, endpoint and generation controls in Edit.",
  ollama_unavailable: "Start the Ollama daemon, then test again.",
  ollama_not_installed: "Install Ollama from ollama.com; Flow starts it for you after that.",
  ollama_start_failed:
    "Ollama would not start. Its own message is above; Diagnostics has the full log.",
  ollama_error: "Ollama answered with an error. Its own message is above.",
  model_missing: "Pull the model first - use Pull below, or `ollama pull <model>`.",
  provider_authentication_failed: "The provider rejected this API key. Check it in Edit.",
  provider_payment_required:
    "This account is out of credit. Add credit with the provider, or pick a free model.",
  provider_rate_limited:
    "The provider is rate-limiting this key. Wait and retry, or choose a less busy model - free tiers throttle hardest.",
  provider_endpoint_or_model_missing:
    "Nothing is served at that path. Check the base URL, and that the model name matches exactly.",
  provider_http_error: "The provider returned an error. Its own message is above.",
  provider_disabled: "This profile is switched off. Enable it in Edit, then test again.",
  provider_kind_invalid:
    "This profile's provider type is not one this build supports. Recreate it with a listed type.",
  provider_kind_unsupported:
    "This profile's provider type is not one this build supports. Recreate it with a listed type.",
  provider_inference_probe_failed:
    "The endpoint answered but could not generate. The model may be too large to load.",
  provider_inference_probe_unsupported:
    "This adapter cannot verify inference; connectivity was checked instead.",
  provider_unavailable:
    "Nothing answered at this base URL. Check the address and that the server is up.",
  provider_secret_missing: "No API key is stored for this profile. Add one in Edit.",
};

function testFailureHint(code: string | null | undefined): string {
  return code ? (TEST_FAILURE_HINTS[code] ?? "") : "";
}

export function ProviderSettingsPanel({ bootstrap, refresh, onSelect, onRuntimeChange }: Props) {
  const [editing, setEditing] = useState<string | "new" | null>(null);
  const [kind, setKind] = useState<ProviderKind>("ollama");
  const [name, setName] = useState(providerPresets.ollama.name);
  const [url, setUrl] = useState(providerPresets.ollama.url);
  const [model, setModel] = useState(providerPresets.ollama.model);
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [status, setStatus] = useState<Record<string, string>>({});
  const confirm = useConfirm();
  const [models, setModels] = useState<string[]>([]);
  const [modelMetadata, setModelMetadata] = useState<ModelInfo[]>([]);
  const [capabilities, setCapabilities] = useState<ProviderCapabilities>(unknownCapabilities);
  const [reasoning, setReasoning] = useState<ReasoningOptions | null>(null);
  const [contextWindow, setContextWindow] = useState(32768);
  const [maxOutputTokens, setMaxOutputTokens] = useState(4096);
  const [pullModel, setPullModel] = useState("");
  const [pullOperation, setPullOperation] = useState<OperationRecord | null>(null);
  const formGeneration = useRef(0);
  const discoverRef = useRef(discover);
  // Keep the pull timer stable while using the current form and endpoint.
  useEffect(() => {
    discoverRef.current = discover;
  });

  const pullId = pullOperation?.id;
  const pullProviderId = pullOperation?.provider_id;
  const pullStatus = pullOperation?.status;
  useEffect(() => {
    if (!pullId || !pullProviderId || !["queued", "running"].includes(pullStatus ?? "")) return;
    let active = true;
    let inFlight = false;
    const timer = window.setInterval(() => {
      if (inFlight) return;
      inFlight = true;
      void backend
        .operation(pullId)
        .then((next) => {
          if (!active) return;
          setPullOperation(next);
          const progress = next.progress == null ? "" : ` ${Math.round(next.progress * 100)}%`;
          setStatus((value) => ({ ...value, [next.provider_id]: `${next.message}${progress}` }));
          if (next.status === "succeeded") {
            setModel(next.target);
            void discoverRef.current(next.provider_id);
          }
        })
        .catch((error) => {
          if (!active) return;
          setStatus((value) => ({
            ...value,
            [pullProviderId]: error instanceof Error ? error.message : String(error),
          }));
        })
        .finally(() => {
          inFlight = false;
        });
    }, 1_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [pullId, pullProviderId, pullStatus]);

  function resetForm(nextKind: ProviderKind = "ollama") {
    formGeneration.current += 1;
    const preset = providerPresets[nextKind];
    setKind(nextKind);
    setName(preset.name);
    setUrl(preset.url);
    setModel(preset.model);
    setApiKey("");
    setEnabled(true);
    setModels([]);
    setModelMetadata([]);
    setCapabilities(unknownCapabilities);
    setReasoning(null);
    setContextWindow(32768);
    setMaxOutputTokens(4096);
    setPullModel("");
    setPullOperation(null);
  }

  function beginAdd() {
    resetForm("ollama");
    setEditing("new");
  }

  function beginEdit(provider: ProviderProfile) {
    formGeneration.current += 1;
    setEditing(provider.id);
    setKind(provider.kind);
    setName(provider.name);
    setUrl(provider.base_url);
    setModel(provider.model);
    setApiKey("");
    setEnabled(provider.enabled);
    setModels([]);
    setModelMetadata([]);
    setCapabilities(provider.capabilities);
    setReasoning(provider.reasoning ?? null);
    setContextWindow(provider.context_window);
    setMaxOutputTokens(provider.max_output_tokens);
    setPullModel(provider.model);
    setPullOperation(null);
  }

  async function save() {
    const key = editing ?? "new";
    setStatus((value) => ({ ...value, [key]: "Saving…" }));
    try {
      const common = {
        name,
        base_url: kind === "openrouter" ? providerPresets.openrouter.url : url,
        model,
        enabled,
        capabilities,
        reasoning,
        context_window: contextWindow,
        max_output_tokens: maxOutputTokens,
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      };
      const saved =
        editing && editing !== "new"
          ? await backend.updateProvider(editing, common)
          : await backend.createProvider({ ...common, kind });
      setStatus((value) => ({
        ...value,
        [saved.id]: "Saved. Use Test when you want to verify the connection.",
      }));
      setEditing(null);
      setApiKey("");
      await refresh();
      if (bootstrap.settings.selected_provider_id === saved.id) onRuntimeChange();
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [key]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function test(provider: ProviderProfile) {
    setStatus((value) => ({ ...value, [provider.id]: "Testing connection…" }));
    try {
      const result = await backend.testProvider(provider.id);
      const hint = result.ok ? "" : testFailureHint(result.code);
      setStatus((value) => ({
        ...value,
        [provider.id]: hint ? `${result.message} ${hint}` : result.message,
      }));
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [provider.id]: error instanceof Error ? error.message : String(error),
      }));
    } finally {
      // Awaited without a catch, a failing refresh threw out of `finally` --
      // replacing the test result the user had just asked for with an unhandled
      // rejection. The stale list is the lesser problem, so it is kept.
      try {
        await refresh();
      } catch {
        /* the card keeps showing the test result, which is what was asked for */
      }
    }
  }

  async function discover(providerId: string) {
    const stored = bootstrap.providers.find((item) => item.id === providerId);
    if (editing === providerId && stored && url !== stored.base_url) {
      setStatus((value) => ({
        ...value,
        [providerId]: "Save the endpoint before discovering models.",
      }));
      return;
    }
    const generation = formGeneration.current;
    setStatus((value) => ({ ...value, [providerId]: "Discovering models…" }));
    try {
      const found = await backend.models(providerId);
      if (generation === formGeneration.current) {
        setModels(found.map((item) => item.id));
        setModelMetadata(found);
        const selected = found.find((item) => item.id === model);
        if (selected) applyMetadata(selected, true);
      }
      setStatus((value) => ({
        ...value,
        [providerId]: found.length
          ? `Discovered ${found.length} model(s).`
          : "No models were returned.",
      }));
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [providerId]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  function applyMetadata(selected: ModelInfo | undefined, preserve = false) {
    setCapabilities(selected?.capabilities ?? unknownCapabilities);
    if (!preserve) setReasoning(null);
    if (selected?.context_window) setContextWindow(selected.context_window);
    if (selected?.max_output_tokens)
      setMaxOutputTokens((value) => Math.min(value, selected.max_output_tokens!));
  }

  async function startPull(providerId: string) {
    const target = pullModel.trim();
    if (!target) return;
    setStatus((value) => ({ ...value, [providerId]: `Starting pull for ${target}…` }));
    try {
      setPullOperation(await backend.pullOllamaModel(providerId, target));
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [providerId]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function cancelPull() {
    if (!pullOperation) return;
    try {
      setPullOperation(await backend.cancelOperation(pullOperation.id));
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [pullOperation.provider_id]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function remove(provider: ProviderProfile) {
    if (
      !(await confirm({
        title: `Remove the provider profile “${provider.name}”?`,
        body: "Its stored credential reference is deleted with it. Tasks and sessions that used it stay readable and can be rebound to another provider.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      await backend.deleteProvider(provider.id);
      await refresh();
      if (bootstrap.settings.selected_provider_id === provider.id) onRuntimeChange();
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [provider.id]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  const storedKey =
    editing && editing !== "new"
      ? bootstrap.providers.find((provider) => provider.id === editing)?.api_key_configured
      : false;
  const valid =
    name.trim() &&
    Number.isInteger(contextWindow) &&
    contextWindow >= 1024 &&
    contextWindow <= 10_000_000 &&
    Number.isInteger(maxOutputTokens) &&
    maxOutputTokens >= 1 &&
    maxOutputTokens <= 1_000_000 &&
    (!reasoning?.thinking_budget ||
      (reasoning.thinking_budget >= 1024 && reasoning.thinking_budget < maxOutputTokens)) &&
    (!providerNeedsApiKey(kind) || storedKey || apiKey.trim());

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>Model providers</strong>
        <p>
          Run a model on this computer with Ollama, or use OpenRouter with an API key. Save
          configuration independently from connection testing; API keys are stored by the operating
          system.
        </p>
      </div>
      {bootstrap.providers.map((provider) => {
        const selected = bootstrap.settings.selected_provider_id === provider.id;
        return (
          <article className={`settings-card ${selected ? "selected" : ""}`} key={provider.id}>
            <div className="settings-card-main">
              <span className={`provider-badge ${provider.kind}`}>
                {providerPresets[provider.kind].badge}
              </span>
              <div>
                <strong>
                  {provider.name}
                  {selected ? " · active" : ""}
                </strong>
                <code>{provider.model || "No model selected"}</code>
                <small>{provider.base_url}</small>
              </div>
            </div>

            <div className="settings-card-meta">
              <span className={`health-pill ${provider.last_health}`}>{provider.last_health}</span>
              <span>
                {provider.api_key_configured
                  ? "Key stored"
                  : providerNeedsApiKey(provider.kind)
                    ? "No key"
                    : "Runs on this computer"}
              </span>
            </div>

            <div className="card-actions">
              {!selected && (
                <button
                  disabled={
                    !provider.enabled ||
                    !provider.model.trim() ||
                    (providerNeedsApiKey(provider.kind) && !provider.api_key_configured)
                  }
                  onClick={() => void onSelect(provider.id)}
                >
                  Use
                </button>
              )}
              <button onClick={() => void test(provider)}>Test</button>
              <button onClick={() => beginEdit(provider)}>Edit</button>
              <button className="danger-link" onClick={() => void remove(provider)}>
                Remove
              </button>
            </div>

            {(status[provider.id] || provider.last_error) && (
              <p className={`inline-status ${provider.last_health === "unhealthy" ? "error" : ""}`}>
                {status[provider.id] || provider.last_error}
              </p>
            )}
          </article>
        );
      })}

      {editing && (
        <article className="settings-card form-card">
          <h3>{editing === "new" ? "Add provider" : "Edit provider"}</h3>
          {editing === "new" && (
            <label className="setting-row">
              <span>Provider</span>
              <select
                value={kind}
                onChange={(event) => resetForm(event.target.value as ProviderKind)}
              >
                {providerTemplates.map((item) => (
                  <option key={item.id} value={item.kind}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>
          )}

          <label className="setting-row">
            <span>Name</span>
            <input value={name} onChange={(event) => setName(event.target.value)} />
          </label>

          {kind !== "openrouter" && (
            <label className="setting-row">
              <span>Base URL</span>
              <input
                className="mono"
                value={url}
                onChange={(event) => {
                  formGeneration.current += 1;
                  setUrl(event.target.value);
                  setModelMetadata([]);
                  setCapabilities(unknownCapabilities);
                  setReasoning(null);
                }}
              />
            </label>
          )}

          <label className="setting-row">
            <span>Model</span>
            <span className="inline-control">
              <input
                className="mono"
                list="provider-model-options"
                value={model}
                onChange={(event) => {
                  formGeneration.current += 1;
                  setModel(event.target.value);
                  applyMetadata(modelMetadata.find((item) => item.id === event.target.value));
                }}
              />
              {editing !== "new" && (
                <button onClick={() => void discover(editing)}>Discover</button>
              )}
            </span>
            <datalist id="provider-model-options">
              {models.map((item) => (
                <option value={item} key={item} />
              ))}
            </datalist>
          </label>

          <label className="setting-row">
            <span>Context window</span>
            <input
              type="number"
              min={1024}
              max={10_000_000}
              step={1}
              value={contextWindow}
              onChange={(event) => setContextWindow(Number(event.target.value))}
            />
          </label>
          <label className="setting-row">
            <span>Maximum output tokens</span>
            <input
              type="number"
              min={1}
              max={1_000_000}
              step={1}
              value={maxOutputTokens}
              onChange={(event) => setMaxOutputTokens(Number(event.target.value))}
            />
          </label>
          <ModelControls
            capabilities={capabilities}
            onCapabilities={setCapabilities}
            reasoning={reasoning}
            onReasoning={setReasoning}
            editable={false}
          />

          {kind === "ollama" && editing !== "new" && (
            <label className="setting-row">
              <span>Pull a model</span>
              <span className="inline-control">
                <input
                  className="mono"
                  value={pullModel}
                  onChange={(event) => setPullModel(event.target.value)}
                  placeholder="qwen3:8b"
                />
                <button
                  disabled={!pullModel.trim() || pullOperation?.status === "running"}
                  onClick={() => void startPull(editing)}
                >
                  Pull
                </button>
                {pullOperation && ["queued", "running"].includes(pullOperation.status) && (
                  <button onClick={() => void cancelPull()}>Cancel</button>
                )}
              </span>
            </label>
          )}

          {providerNeedsApiKey(kind) && (
            <label className="setting-row">
              <span>{`${providerPresets[kind].label} API key`}</span>
              <input
                type="password"
                autoComplete="new-password"
                value={apiKey}
                onChange={(event) => setApiKey(event.target.value)}
              />
            </label>
          )}

          <label className="toggle-row">
            <span>Profile enabled</span>
            <input
              type="checkbox"
              checked={enabled}
              onChange={(event) => setEnabled(event.target.checked)}
            />
          </label>

          <div className="button-row">
            <button
              className="quiet-action"
              onClick={() => {
                setEditing(null);
                setApiKey("");
              }}
            >
              Cancel
            </button>
            <button className="primary-action" disabled={!valid} onClick={() => void save()}>
              Save provider
            </button>
          </div>

          {status[editing] && <p className="inline-status error">{status[editing]}</p>}
        </article>
      )}
      {!editing && (
        <button className="add-card" onClick={beginAdd}>
          ＋ Add provider profile
        </button>
      )}
    </div>
  );
}
