import { useEffect, useRef, useState } from "react";
import { backend } from "../api/client";
import type {
  Bootstrap,
  ModelInfo,
  ProviderCapabilities,
  OperationRecord,
  ProviderKind,
  ProviderProfile,
  ProviderRuntimeStatus,
  ReasoningOptions,
  VllmRuntimeConfig,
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

const defaultRuntime: VllmRuntimeConfig = {
  mode: "managed",
  model_path: null,
  served_model_name: "",
  chat_template_path: null,
  tool_call_parser: null,
  reasoning_parser: null,
  tensor_parallel_size: 1,
  gpu_memory_utilization: 0.9,
  wsl_distribution: null,
};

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
  ollama_error: "Ollama answered with an error. Its own message is above.",
  model_missing: "Pull the model first - use Pull below, or `ollama pull <model>`.",
  provider_authentication_failed: "The provider rejected this API key. Check it in Edit.",
  provider_payment_required:
    "This account is out of credit. Add credit with the provider, or pick a free model.",
  provider_rate_limited:
    "The provider is rate-limiting this key. Wait and retry, or choose a less busy model - free tiers throttle hardest.",
  provider_refused:
    "The model's safeguards declined the test prompt. Test again, or choose another model.",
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
  const [kind, setKind] = useState<ProviderKind>("openrouter");
  const [name, setName] = useState(providerPresets.openrouter.name);
  const [url, setUrl] = useState(providerPresets.openrouter.url);
  const [model, setModel] = useState(providerPresets.openrouter.model);
  const [apiKey, setApiKey] = useState("");
  const [runtime, setRuntime] = useState<VllmRuntimeConfig>(defaultRuntime);
  const [enabled, setEnabled] = useState(true);
  const [status, setStatus] = useState<Record<string, string>>({});
  const confirm = useConfirm();
  const [models, setModels] = useState<string[]>([]);
  const [modelMetadata, setModelMetadata] = useState<ModelInfo[]>([]);
  const [capabilities, setCapabilities] = useState<ProviderCapabilities>(unknownCapabilities);
  const [reasoning, setReasoning] = useState<ReasoningOptions | null>(null);
  const [contextWindow, setContextWindow] = useState(32768);
  const [maxOutputTokens, setMaxOutputTokens] = useState(4096);
  const [runtimeStatus, setRuntimeStatus] = useState<Record<string, ProviderRuntimeStatus>>({});
  const [runtimeLogs, setRuntimeLogs] = useState<Record<string, string[]>>({});
  const [pullModel, setPullModel] = useState("");
  const [pullOperation, setPullOperation] = useState<OperationRecord | null>(null);
  const formGeneration = useRef(0);
  const discoverRef = useRef(discover);
  // Keep the pull timer stable while using the current form and endpoint.
  useEffect(() => {
    discoverRef.current = discover;
  });

  useEffect(() => {
    let active = true;
    for (const provider of bootstrap.providers) {
      if (provider.kind !== "vllm" || provider.runtime?.mode !== "managed") continue;
      void backend
        .providerRuntime(provider.id)
        .then((result) => {
          if (!active) return;
          setRuntimeStatus((value) => ({ ...value, [provider.id]: result }));
        })
        .catch((error) => {
          if (!active) return;
          setStatus((value) => ({
            ...value,
            [provider.id]: error instanceof Error ? error.message : String(error),
          }));
        });
    }
    return () => {
      active = false;
    };
  }, [bootstrap.providers]);

  // A managed vLLM server takes up to three minutes to load weights. The status
  // above is fetched once, so a profile that was still "starting" then stayed
  // that way on screen until some unrelated render happened to refetch it --
  // making a working start look like a hang. Poll only while it is in motion.
  const startingProviders = Object.entries(runtimeStatus)
    .filter(([, value]) => value.state === "starting")
    .map(([id]) => id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!startingProviders) return;
    const ids = startingProviders.split(",");
    let active = true;
    let inFlight = false;
    const timer = window.setInterval(() => {
      if (inFlight) return;
      inFlight = true;
      void Promise.allSettled(
        ids.map((id) =>
          backend.providerRuntime(id).then((result) => {
            if (!active) return;
            setRuntimeStatus((value) => ({ ...value, [id]: result }));
          }),
        ),
      ).finally(() => {
        inFlight = false;
      });
    }, 2_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [startingProviders]);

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

  function resetForm(nextKind: ProviderKind = "openrouter") {
    formGeneration.current += 1;
    const preset = providerPresets[nextKind];
    setKind(nextKind);
    setName(preset.name);
    setUrl(preset.url);
    setModel(preset.model);
    setApiKey("");
    setRuntime(defaultRuntime);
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
    resetForm("openrouter");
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
    setRuntime(provider.runtime ?? defaultRuntime);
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
        ...(kind === "vllm" ? { runtime } : {}),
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
    if (preserve && (kind === "vllm" || kind === "openai_compatible") && selected) {
      setCapabilities((value) => ({
        ...value,
        ...Object.fromEntries(
          Object.entries(selected.capabilities).filter(
            ([key, item]) =>
              item != null && (key !== "raw" || selected.capabilities.raw.length > 0),
          ),
        ),
      }));
    } else {
      setCapabilities(selected?.capabilities ?? unknownCapabilities);
    }
    if (!preserve) setReasoning(null);
    if (selected?.context_window) setContextWindow(selected.context_window);
    if (selected?.max_output_tokens)
      setMaxOutputTokens((value) => Math.min(value, selected.max_output_tokens!));
  }

  async function controlRuntime(providerId: string, action: "start" | "stop" | "restart") {
    setStatus((value) => ({ ...value, [providerId]: `${action}ing vLLM…` }));
    try {
      const result =
        action === "start"
          ? await backend.startProviderRuntime(providerId)
          : action === "stop"
            ? await backend.stopProviderRuntime(providerId)
            : await backend.restartProviderRuntime(providerId);
      setRuntimeStatus((value) => ({ ...value, [providerId]: result }));
      setStatus((value) => ({ ...value, [providerId]: `vLLM is ${result.state}.` }));
      await refresh();
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [providerId]: error instanceof Error ? error.message : String(error),
      }));
    }
  }

  async function showRuntimeLogs(providerId: string) {
    try {
      const result = await backend.providerRuntimeLogs(providerId, 200);
      setRuntimeLogs((value) => ({ ...value, [providerId]: result.lines }));
    } catch (error) {
      setStatus((value) => ({
        ...value,
        [providerId]: error instanceof Error ? error.message : String(error),
      }));
    }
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
        body: "Its stored credential reference is deleted with it. Conversations that used it stay readable and can be rebound to another provider.",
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

  async function browseModel() {
    const generation = formGeneration.current;
    const selected = await window.flowDesktop?.selectModelFolder?.();
    if (!selected || generation !== formGeneration.current) return;
    const parts = selected.split(/[\\/]/).filter(Boolean);
    const served = runtime.served_model_name || parts[parts.length - 1] || "";
    setRuntime({ ...runtime, model_path: selected, served_model_name: served });
    if (!model) setModel(served);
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
    (!providerNeedsApiKey(kind) || storedKey || apiKey.trim()) &&
    (kind !== "vllm" || runtime.mode === "external" || runtime.model_path);

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>Model providers</strong>
        <p>
          Save configuration independently from connection testing. API keys are stored by the
          operating system.
        </p>
      </div>
      {bootstrap.providers.map((provider) => {
        const selected = bootstrap.settings.selected_provider_id === provider.id;
        const managed = provider.kind === "vllm" && provider.runtime?.mode === "managed";
        const live = runtimeStatus[provider.id];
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
                <small>
                  {managed ? provider.runtime?.model_path || "No model folder" : provider.base_url}
                </small>
              </div>
            </div>

            <div className="settings-card-meta">
              <span className={`health-pill ${provider.last_health}`}>{provider.last_health}</span>
              <span>
                {provider.api_key_configured
                  ? "Key stored"
                  : providerNeedsApiKey(provider.kind)
                    ? "No key"
                    : "Local / optional key"}
              </span>
              {managed && <span>{live?.state ?? "stopped"}</span>}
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
              {managed && (
                <button
                  onClick={() =>
                    void controlRuntime(provider.id, live?.state === "running" ? "stop" : "start")
                  }
                >
                  {live?.state === "running" ? "Stop" : "Start"}
                </button>
              )}
              {managed && live?.state === "running" && (
                <button onClick={() => void controlRuntime(provider.id, "restart")}>Restart</button>
              )}
              {managed && <button onClick={() => void showRuntimeLogs(provider.id)}>Logs</button>}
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
            {runtimeLogs[provider.id] && (
              <pre className="runtime-log" aria-label={`${provider.name} runtime logs`}>
                {runtimeLogs[provider.id].join("\n") || "No runtime output yet."}
              </pre>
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

          {kind === "vllm" && (
            <label className="setting-row">
              <span>Runtime mode</span>
              <select
                value={runtime.mode}
                onChange={(event) =>
                  setRuntime({
                    ...runtime,
                    mode: event.target.value as VllmRuntimeConfig["mode"],
                  })
                }
              >
                <option value="managed">Managed</option>
                <option value="external">External endpoint</option>
              </select>
            </label>
          )}

          {kind === "vllm" && runtime.mode === "managed" && (
            <label className="setting-row">
              <span>Model folder (.safetensors)</span>
              <span className="inline-control">
                <input
                  className="mono"
                  value={runtime.model_path ?? ""}
                  onChange={(event) =>
                    setRuntime({ ...runtime, model_path: event.target.value || null })
                  }
                />
                <button type="button" onClick={() => void browseModel()}>
                  Browse…
                </button>
              </span>
            </label>
          )}

          <label className="setting-row">
            <span>{kind === "vllm" ? "Served model name" : "Model"}</span>
            <span className="inline-control">
              <input
                className="mono"
                list="provider-model-options"
                value={model}
                onChange={(event) => {
                  formGeneration.current += 1;
                  setModel(event.target.value);
                  applyMetadata(modelMetadata.find((item) => item.id === event.target.value));
                  if (kind === "vllm") {
                    setRuntime({ ...runtime, served_model_name: event.target.value });
                  }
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
            editable={kind === "vllm" || kind === "openai_compatible"}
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

          {kind === "vllm" && runtime.mode === "managed" && (
            <>
              <label className="setting-row">
                <span>Chat template path (optional)</span>
                <input
                  className="mono"
                  value={runtime.chat_template_path ?? ""}
                  onChange={(event) =>
                    setRuntime({
                      ...runtime,
                      chat_template_path: event.target.value || null,
                    })
                  }
                />
              </label>
              <label className="setting-row">
                <span>Tool-call parser</span>
                <input
                  className="mono"
                  value={runtime.tool_call_parser ?? ""}
                  onChange={(event) =>
                    setRuntime({
                      ...runtime,
                      tool_call_parser: event.target.value || null,
                    })
                  }
                />
              </label>
              <label className="setting-row">
                <span>Reasoning parser (optional)</span>
                <input
                  className="mono"
                  value={runtime.reasoning_parser ?? ""}
                  onChange={(event) =>
                    setRuntime({
                      ...runtime,
                      reasoning_parser: event.target.value || null,
                    })
                  }
                  placeholder="qwen3 or deepseek_r1"
                />
              </label>
              <label className="setting-row">
                <span>Tensor parallel size</span>
                <input
                  type="number"
                  min={1}
                  max={64}
                  value={runtime.tensor_parallel_size}
                  onChange={(event) =>
                    setRuntime({
                      ...runtime,
                      tensor_parallel_size: Number(event.target.value) || 1,
                    })
                  }
                />
              </label>
              <label className="setting-row">
                <span>GPU memory utilization</span>
                <input
                  type="number"
                  min={0.1}
                  max={1}
                  step={0.05}
                  value={runtime.gpu_memory_utilization}
                  onChange={(event) =>
                    setRuntime({
                      ...runtime,
                      gpu_memory_utilization: Number(event.target.value) || 0.9,
                    })
                  }
                />
              </label>
              {window.flowDesktop?.platform === "win32" && (
                <label className="setting-row">
                  <span>WSL distribution (optional)</span>
                  <input
                    value={runtime.wsl_distribution ?? ""}
                    onChange={(event) =>
                      setRuntime({
                        ...runtime,
                        wsl_distribution: event.target.value || null,
                      })
                    }
                  />
                </label>
              )}
            </>
          )}

          {kind === "vllm" && runtime.mode === "external" && (
            <p className="field-help">
              Reasoning separation is configured on the external vLLM server with{" "}
              <code>--reasoning-parser</code>.
            </p>
          )}

          {(providerNeedsApiKey(kind) ||
            kind === "openai_compatible" ||
            (kind === "vllm" && runtime.mode === "external")) && (
            <label className="setting-row">
              <span>
                {providerNeedsApiKey(kind)
                  ? `${providerPresets[kind].label} API key`
                  : "API key (optional)"}
              </span>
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
