import { useId, useState } from "react";
import { backend } from "../api/client";
import type { Bootstrap, PermissionMode, ProviderKind, VllmRuntimeConfig } from "../api/types";
import { providerNeedsApiKey, providerPresets, providerTemplates } from "../providers";
import { FridayLogo } from "./brand/FridayLogo";

interface Props {
  bootstrap: Bootstrap;
  onComplete: () => Promise<void>;
}

const defaultVllmRuntime: VllmRuntimeConfig = {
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

export function Onboarding({ bootstrap, onComplete }: Props) {
  const initial = bootstrap.providers.find(
    (provider) => provider.id === bootstrap.settings.selected_provider_id,
  );
  const [step, setStep] = useState(0);
  const [kind, setKind] = useState<ProviderKind>(initial?.kind ?? "openrouter");
  const [name, setName] = useState(initial?.name ?? providerPresets.openrouter.name);
  const [baseUrl, setBaseUrl] = useState(initial?.base_url ?? providerPresets.openrouter.url);
  const [model, setModel] = useState(initial?.model ?? providerPresets.openrouter.model);
  const [apiKey, setApiKey] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const modelOptionsId = useId();
  const [providerId, setProviderId] = useState<string | null>(initial?.id ?? null);
  const [runtime, setRuntime] = useState<VllmRuntimeConfig>(initial?.runtime ?? defaultVllmRuntime);
  const [workspacePath, setWorkspacePath] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My project");
  const [workspaceId, setWorkspaceId] = useState<string | null>(
    bootstrap.settings.selected_workspace_id ?? bootstrap.workspaces[0]?.id ?? null,
  );
  const [permission, setPermission] = useState<PermissionMode>("supervised");
  const [message, setMessage] = useState("");
  const [working, setWorking] = useState(false);
  const workspacePathId = useId();
  // What the saved provider looks like, so the form can tell whether it holds
  // anything unsaved. The first step used to offer "Continue" beside "Save
  // provider", and Continue -- the prominent button -- quietly discarded a
  // freshly typed API key and model.
  const [savedForm, setSavedForm] = useState<string | null>(() =>
    initial
      ? formSignature(
          initial.kind,
          initial.name,
          initial.base_url,
          initial.model,
          initial.runtime ?? defaultVllmRuntime,
          "",
        )
      : null,
  );
  const unsaved =
    providerId === null || formSignature(kind, name, baseUrl, model, runtime, apiKey) !== savedForm;

  function chooseProvider(next: ProviderKind) {
    const preset = providerPresets[next];
    const existing = bootstrap.providers.find((provider) => provider.kind === next);
    setKind(next);
    setProviderId(existing?.id ?? null);
    setName(existing?.name ?? preset.name);
    setBaseUrl(existing?.base_url ?? preset.url);
    setModel(existing?.model ?? preset.model);
    setRuntime(existing?.runtime ?? defaultVllmRuntime);
    setSavedForm(
      existing
        ? formSignature(
            next,
            existing.name,
            existing.base_url,
            existing.model,
            existing.runtime ?? defaultVllmRuntime,
            "",
          )
        : null,
    );
    setApiKey("");
    setModels([]);
    setMessage("");
  }

  /** Save the form; resolves to the saved provider's id, or null on failure. */
  async function saveProvider(): Promise<string | null> {
    setWorking(true);
    setMessage("Saving provider…");
    try {
      const value = {
        name,
        base_url: kind === "openrouter" ? providerPresets.openrouter.url : baseUrl,
        model,
        ...(kind === "vllm" ? { runtime } : {}),
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      };
      const saved = providerId
        ? await backend.updateProvider(providerId, value)
        : await backend.createProvider({ ...value, kind });
      setProviderId(saved.id);
      setApiKey("");
      setSavedForm(formSignature(kind, name, baseUrl, model, runtime, ""));
      setMessage("Provider saved.");
      return saved.id;
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
      return null;
    } finally {
      setWorking(false);
    }
  }

  async function testProvider() {
    // Testing what is on screen means saving it first; testing the previous
    // save while showing different values would report on the wrong thing.
    const id = unsaved ? await saveProvider() : providerId;
    if (!id) return;
    setWorking(true);
    setMessage("Testing connection…");
    try {
      const result = await backend.testProvider(id);
      setMessage(result.message);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function discoverModels() {
    const id = unsaved ? await saveProvider() : providerId;
    if (!id) return;
    setWorking(true);
    setMessage("Discovering models…");
    try {
      const found = await backend.models(id);
      setModels(found.map((item) => item.id));
      setMessage(found.length ? `Discovered ${found.length} model(s).` : "No models returned.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function saveAndContinue() {
    if (unsaved && !(await saveProvider())) return;
    setMessage("");
    setStep(1);
  }

  async function browseModel() {
    const selected = await window.openFridayDesktop?.selectModelFolder?.();
    if (selected) {
      setRuntime({ ...runtime, model_path: selected });
      if (!runtime.served_model_name) {
        const parts = selected.split(/[\\/]/).filter(Boolean);
        const served = parts[parts.length - 1] ?? "";
        setRuntime((current) => ({ ...current, model_path: selected, served_model_name: served }));
        setModel(served);
      }
    }
  }

  async function browseWorkspace() {
    const selected = await window.openFridayDesktop?.selectWorkspace?.();
    if (!selected) return;
    setWorkspacePath(selected);
    const parts = selected.split(/[\\/]/).filter(Boolean);
    setWorkspaceName(parts[parts.length - 1] || "My project");
  }

  async function saveWorkspace() {
    if (workspaceId || !workspacePath.trim()) {
      setStep(2);
      return;
    }
    setWorking(true);
    try {
      const created = await backend.createWorkspace({
        name: workspaceName,
        path: workspacePath,
        permission_mode: permission,
        execution_profile: "no_exec",
        trusted: false,
        research_enabled: false,
      });
      setWorkspaceId(created.id);
      setStep(2);
      setMessage("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  async function finish() {
    setWorking(true);
    try {
      const current = await backend.bootstrap();
      if (workspaceId) {
        await backend.updateWorkspace(workspaceId, { permission_mode: permission });
      }
      await backend.saveSettings({
        ...current.settings,
        onboarding_completed: true,
        selected_provider_id: providerId,
        selected_workspace_id: workspaceId,
        default_permission_mode: permission,
      });
      await onComplete();
    } catch (error) {
      setMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  const keyStored = Boolean(
    bootstrap.providers.find((provider) => provider.id === providerId)?.api_key_configured,
  );
  const canSaveProvider =
    name.trim() &&
    (!providerNeedsApiKey(kind) || keyStored || apiKey.trim()) &&
    (kind !== "vllm" || runtime.mode === "external" || Boolean(runtime.model_path));

  return (
    <main className="onboarding-shell">
      <section className="onboarding-card" aria-labelledby="onboarding-title">
        <div className="brand-lockup">
          <span className="brand-mark">
            <FridayLogo size={21} />
          </span>{" "}
          open Friday
        </div>
        <div
          className="step-track"
          role="progressbar"
          aria-label="Initial setup progress"
          aria-valuemin={1}
          aria-valuemax={3}
          aria-valuenow={step + 1}
        >
          {[0, 1, 2].map((item) => (
            <span aria-hidden="true" key={item} className={item <= step ? "active" : ""} />
          ))}
        </div>

        {step === 0 && (
          <div className="setup-step">
            <p className="eyebrow">Step 1 · model provider</p>
            <h1 id="onboarding-title">Connect a model when you are ready</h1>
            <p className="muted">
              Choose a model provider. You can skip this and configure it later in Settings.
            </p>
            <div className="choice-grid">
              {providerTemplates.map((item) => (
                <button
                  type="button"
                  disabled={working}
                  aria-pressed={kind === item.kind}
                  key={item.id}
                  className={`choice-card ${kind === item.kind ? "selected" : ""}`}
                  onClick={() => chooseProvider(item.kind)}
                >
                  <strong>
                    {item.label}
                    {item.recommended && <em className="recommendation-badge">Recommended</em>}
                  </strong>
                  <span>{item.description}</span>
                </button>
              ))}
            </div>
            <Field label="Profile name" value={name} onChange={setName} />
            {kind !== "openrouter" && (
              <Field label="Base URL" value={baseUrl} onChange={setBaseUrl} mono />
            )}
            {kind === "vllm" && (
              <>
                <label className="field-group">
                  <span>Runtime mode</span>
                  <select
                    className="field-control"
                    value={runtime.mode}
                    onChange={(event) =>
                      setRuntime({
                        ...runtime,
                        mode: event.target.value as VllmRuntimeConfig["mode"],
                      })
                    }
                  >
                    <option value="managed">Managed local model</option>
                    <option value="external">External vLLM endpoint</option>
                  </select>
                </label>
                {runtime.mode === "managed" && (
                  <div className="field-group">
                    <label htmlFor="onboarding-model-folder">Model folder (.safetensors)</label>
                    <div className="path-picker">
                      <input
                        id="onboarding-model-folder"
                        value={runtime.model_path ?? ""}
                        onChange={(event) =>
                          setRuntime({
                            ...runtime,
                            model_path: event.target.value || null,
                          })
                        }
                        placeholder="Select a model directory"
                      />
                      <button type="button" onClick={() => void browseModel()}>
                        Browse…
                      </button>
                    </div>
                  </div>
                )}
                {runtime.mode === "managed" && (
                  <>
                    <Field
                      label="Tool-call parser (optional)"
                      value={runtime.tool_call_parser ?? ""}
                      onChange={(value) =>
                        setRuntime({ ...runtime, tool_call_parser: value || null })
                      }
                      mono
                    />
                    <Field
                      label="Reasoning parser (optional)"
                      value={runtime.reasoning_parser ?? ""}
                      onChange={(value) =>
                        setRuntime({ ...runtime, reasoning_parser: value || null })
                      }
                      placeholder="qwen3 or deepseek_r1"
                      mono
                    />
                  </>
                )}
                {runtime.mode === "external" && (
                  <p className="muted">
                    Configure reasoning on the external vLLM server with{" "}
                    <code>--reasoning-parser</code>.
                  </p>
                )}
              </>
            )}
            <Field
              label={kind === "vllm" ? "Served model name" : "Model"}
              value={model}
              onChange={(value) => {
                setModel(value);
                if (kind === "vllm") {
                  setRuntime({ ...runtime, served_model_name: value });
                }
              }}
              placeholder={
                kind === "ollama" ? "Select later or enter an installed model" : "Model ID"
              }
              mono
              list={modelOptionsId}
            />
            <datalist id={modelOptionsId}>
              {models.map((id) => (
                <option key={id} value={id} />
              ))}
            </datalist>
            {(providerNeedsApiKey(kind) ||
              kind === "openai_compatible" ||
              (kind === "vllm" && runtime.mode === "external")) && (
              <Field
                label={
                  providerNeedsApiKey(kind)
                    ? `${providerPresets[kind].label} API key`
                    : "API key (optional)"
                }
                value={apiKey}
                onChange={setApiKey}
                secret
              />
            )}
            {message && <Status text={message} />}
            <div className="button-row">
              <button
                className="quiet-action"
                disabled={working || (unsaved ? !canSaveProvider : !providerId)}
                onClick={() => void discoverModels()}
              >
                Discover models
              </button>
              <button
                className="quiet-action"
                onClick={() => {
                  setMessage("");
                  setStep(1);
                }}
              >
                Configure later
              </button>
              <button
                className="quiet-action"
                disabled={working || (unsaved ? !canSaveProvider : !providerId)}
                onClick={() => void testProvider()}
              >
                Test connection
              </button>
              <button
                className="primary-action"
                disabled={working || (unsaved && !canSaveProvider)}
                onClick={() => void saveAndContinue()}
              >
                {unsaved ? "Save and continue" : "Continue"}
              </button>
            </div>
          </div>
        )}

        {step === 1 && (
          <div className="setup-step">
            <p className="eyebrow">Step 2 · workspace</p>
            <h1 id="onboarding-title">Open a project folder</h1>
            <p className="muted">
              A workspace is optional until you ask open Friday to inspect or modify project files.
            </p>
            {bootstrap.workspaces.length > 0 && (
              <select
                className="field-control"
                value={workspaceId ?? ""}
                onChange={(event) => setWorkspaceId(event.target.value || null)}
              >
                <option value="">No workspace yet</option>
                {bootstrap.workspaces.map((item) => (
                  <option value={item.id} key={item.id}>
                    {item.name} — {item.path}
                  </option>
                ))}
              </select>
            )}
            {!workspaceId && (
              <>
                <Field label="Workspace name" value={workspaceName} onChange={setWorkspaceName} />
                <div className="field-group">
                  <label htmlFor={workspacePathId}>Folder</label>
                  <div className="path-picker">
                    <input
                      id={workspacePathId}
                      value={workspacePath}
                      onChange={(event) => setWorkspacePath(event.target.value)}
                      placeholder="Select a project folder"
                    />
                    <button type="button" onClick={() => void browseWorkspace()}>
                      Browse…
                    </button>
                  </div>
                </div>
              </>
            )}
            {message && <Status text={message} />}
            <div className="button-row">
              <button className="quiet-action" onClick={() => setStep(0)}>
                Back
              </button>
              <button className="quiet-action" onClick={() => setStep(2)}>
                Configure later
              </button>
              <button
                className="primary-action"
                disabled={working}
                onClick={() => void saveWorkspace()}
              >
                Continue
              </button>
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="setup-step">
            <p className="eyebrow">Step 3 · permissions</p>
            <h1 id="onboarding-title">Choose an approval posture</h1>
            <p className="muted">
              Supervised keeps reads fast and asks before writes, commands, destructive actions, or
              network access.
            </p>
            <div className="permission-list">
              {PERMISSION_CHOICES.map(([id, title, copy]) => (
                <label
                  className={`permission-card ${permission === id ? "selected" : ""}`}
                  key={id}
                  aria-label={title}
                >
                  <input
                    type="radio"
                    name="permission"
                    checked={permission === id}
                    onChange={() => setPermission(id)}
                  />
                  <span>
                    <strong>
                      {title}
                      {id === "supervised" && <em>Recommended</em>}
                    </strong>
                    <small>{copy}</small>
                  </span>
                </label>
              ))}
            </div>
            {message && <Status text={message} />}
            <div className="button-row">
              <button className="quiet-action" onClick={() => setStep(1)}>
                Back
              </button>
              <button className="primary-action" disabled={working} onClick={() => void finish()}>
                {working ? "Opening…" : "Open workbench"}
              </button>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}

/** The three postures offered on the last onboarding step. */
const PERMISSION_CHOICES: [PermissionMode, string, string][] = [
  ["supervised", "Supervised", "Reads run freely; writes, commands, and network access ask first."],
  ["strict", "Strict", "Review every write and command."],
  ["full", "Full", "Fewer prompts in explicitly trusted workspaces."],
];

/** A comparable snapshot of the provider form, for detecting unsaved edits. */
function formSignature(
  kind: ProviderKind,
  name: string,
  baseUrl: string,
  model: string,
  runtime: VllmRuntimeConfig,
  apiKey: string,
): string {
  return JSON.stringify([
    kind,
    name,
    // OpenRouter's URL is fixed on save, so an edited field there is not a change.
    kind === "openrouter" ? "" : baseUrl,
    model,
    kind === "vllm" ? runtime : null,
    apiKey.trim(),
  ]);
}

function Field({
  label,
  value,
  onChange,
  placeholder,
  mono,
  secret,
  list,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  mono?: boolean;
  secret?: boolean;
  list?: string;
}) {
  const id = useId();
  return (
    <div className="field-group">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        list={list}
        autoComplete={secret ? "new-password" : undefined}
        className={mono ? "mono" : ""}
        type={secret ? "password" : "text"}
        value={value}
        placeholder={placeholder}
        onChange={(event) => onChange(event.target.value)}
      />
    </div>
  );
}

function Status({ text }: { text: string }) {
  return (
    <div className="setup-status" role="status">
      {text}
    </div>
  );
}
