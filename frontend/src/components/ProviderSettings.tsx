import { useEffect, useRef, useState, type FormEvent } from "react";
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
import { useFocusOnMount } from "../hooks/useFocusOnMount";
import { HEALTH_LABEL } from "../lib/healthLabel";
import { providerHint } from "../lib/providerHints";
import { providerNeedsApiKey, providerPresets, providerTemplates } from "../providers";
import { useConfirm } from "./ConfirmDialog";
import { ModelControls, unknownCapabilities } from "./ModelControls";
import { NumberRow } from "./settings/rows";

interface Props {
  bootstrap: Bootstrap;
  refresh: () => Promise<void>;
  onSelect: (id: string) => Promise<void>;
  onRuntimeChange: () => void;
}

/** What happened to a profile, and whether it went wrong. */
interface Note {
  text: string;
  bad?: boolean;
}

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}

const RUNNING = ["queued", "running"];

export function ProviderSettingsPanel({ bootstrap, refresh, onSelect, onRuntimeChange }: Props) {
  const [editing, setEditing] = useState<string | "new" | null>(null);
  const [kind, setKind] = useState<ProviderKind>("ollama");
  const [name, setName] = useState(providerPresets.ollama.name);
  const [url, setUrl] = useState(providerPresets.ollama.url);
  const [model, setModel] = useState(providerPresets.ollama.model);
  const [apiKey, setApiKey] = useState("");
  const [enabled, setEnabled] = useState(true);
  const [status, setStatus] = useState<Record<string, Note>>({});
  /** The profile being saved, tested or searched, so one press is one request. */
  const [busy, setBusy] = useState<string | null>(null);
  const note = (key: string, text: string, bad = false) =>
    setStatus((value) => ({ ...value, [key]: { text, bad } }));
  const confirm = useConfirm();
  const focusFirst = useFocusOnMount<HTMLInputElement>();
  /** Counts the times the form was opened, so opening it focuses its start. */
  const [opened, setOpened] = useState(0);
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
    if (!pullId || !pullProviderId || !RUNNING.includes(pullStatus ?? "")) return;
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
          setStatus((value) => ({
            ...value,
            [next.provider_id]: {
              text: `${next.message}${progress}`,
              bad: next.status === "failed",
            },
          }));
          if (next.status === "succeeded") {
            setModel(next.target);
            void discoverRef.current(next.provider_id);
          }
        })
        .catch((error) => {
          if (!active) return;
          setStatus((value) => ({
            ...value,
            [pullProviderId]: { text: errorText(error), bad: true },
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
    setOpened((count) => count + 1);
    note("new", "");
    setEditing("new");
  }

  function beginEdit(provider: ProviderProfile) {
    formGeneration.current += 1;
    setOpened((count) => count + 1);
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
    if (provider.kind !== "ollama") return;
    // A download goes on when Settings closes. Show it again, with its Cancel.
    const generation = formGeneration.current;
    void backend
      .operations(provider.id)
      .then((list) => {
        const running = list.find((item) => RUNNING.includes(item.status));
        if (running && generation === formGeneration.current) {
          setPullOperation(running);
          setPullModel(running.target);
        }
      })
      .catch(() => undefined);
  }

  /** Save the form as it is; the saved profile, or null when it was refused. */
  async function saveForm(): Promise<ProviderProfile | null> {
    const key = editing ?? "new";
    setBusy(key);
    note(key, "Saving…");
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
      setApiKey("");
      await refresh();
      if (bootstrap.settings.selected_provider_id === saved.id) onRuntimeChange();
      return saved;
    } catch (error) {
      note(key, errorText(error), true);
      return null;
    } finally {
      setBusy(null);
    }
  }

  async function save(andTest: boolean) {
    const saved = await saveForm();
    if (!saved) return;
    setEditing(null);
    note(saved.id, "Saved. Press Test to check that it answers before you use it.");
    // The first model is the one to use: there is no other to choose.
    if (!bootstrap.settings.selected_provider_id && saved.enabled && saved.model.trim()) {
      await onSelect(saved.id);
    }
    if (andTest) await test(saved);
  }

  /** Look up the models. A new profile is saved first: that is what is asked. */
  async function discoverFromForm() {
    if (!editing) return;
    if (editing !== "new") {
      await discover(editing);
      return;
    }
    const saved = await saveForm();
    if (!saved) return;
    setEditing(saved.id);
    await discover(saved.id);
  }

  async function test(provider: ProviderProfile) {
    setBusy(provider.id);
    note(provider.id, "Testing connection…");
    try {
      const result = await backend.testProvider(provider.id);
      const hint = result.ok ? "" : providerHint(result.code);
      note(provider.id, hint ? `${result.message} ${hint}` : result.message, !result.ok);
    } catch (error) {
      note(provider.id, errorText(error), true);
    } finally {
      setBusy(null);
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
      note(providerId, "Save the new address first, then look for its models.", true);
      return;
    }
    const generation = formGeneration.current;
    setBusy(providerId);
    note(providerId, "Looking for models…");
    try {
      const found = await backend.models(providerId);
      if (generation === formGeneration.current) {
        setModels(found.map((item) => item.id));
        setModelMetadata(found);
        const selected = found.find((item) => item.id === model);
        if (selected) applyMetadata(selected, true);
        else if (!model.trim() && found[0]) {
          // Nothing chosen yet: start from one that is there.
          setModel(found[0].id);
          applyMetadata(found[0]);
        }
      }
      note(
        providerId,
        found.length
          ? `Found ${found.length} model${found.length === 1 ? "" : "s"}. Choose one in Model.`
          : kind === "ollama"
            ? "Ollama has no models yet. Pull one below, for example qwen3:8b."
            : "No models were returned.",
      );
    } catch (error) {
      note(providerId, errorText(error), true);
    } finally {
      setBusy(null);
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
    note(providerId, `Starting the download of ${target}…`);
    try {
      setPullOperation(await backend.pullOllamaModel(providerId, target));
    } catch (error) {
      note(providerId, errorText(error), true);
    }
  }

  async function cancelPull() {
    if (!pullOperation) return;
    try {
      setPullOperation(await backend.cancelOperation(pullOperation.id));
      note(pullOperation.provider_id, "The download was cancelled.");
    } catch (error) {
      note(pullOperation.provider_id, errorText(error), true);
    }
  }

  async function remove(provider: ProviderProfile) {
    if (
      !(await confirm({
        title: `Remove “${provider.name}”?`,
        body: provider.api_key_configured
          ? "Its API key is deleted with it. Tasks and sessions that used it stay, and can carry on with another model."
          : "Tasks and sessions that used it stay, and can carry on with another model.",
        confirmLabel: "Remove",
        tone: "danger",
      }))
    ) {
      return;
    }
    try {
      await backend.deleteProvider(provider.id);
      await refresh();
      if (editing === provider.id) setEditing(null);
      if (bootstrap.settings.selected_provider_id === provider.id) onRuntimeChange();
    } catch (error) {
      note(provider.id, errorText(error), true);
    }
  }

  const storedKey =
    editing && editing !== "new"
      ? bootstrap.providers.find((provider) => provider.id === editing)?.api_key_configured
      : false;
  const working = busy !== null && busy === editing;
  const pulling = Boolean(pullOperation && RUNNING.includes(pullOperation.status));
  const valid =
    name.trim() &&
    (!reasoning?.thinking_budget ||
      (reasoning.thinking_budget >= 1024 && reasoning.thinking_budget < maxOutputTokens)) &&
    (!providerNeedsApiKey(kind) || storedKey || apiKey.trim());

  return (
    <div className="settings-stack">
      <div className="safety-callout">
        <strong>Where the model runs</strong>
        <p>
          On this computer with Ollama, or in the cloud with OpenRouter and an API key. Test a model
          once before you use it. Keys are kept in your computer&apos;s own credential store, never
          in Flow&apos;s files.
        </p>
      </div>
      {bootstrap.providers.map((provider) => {
        const selected = bootstrap.settings.selected_provider_id === provider.id;
        const said = status[provider.id];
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
              <span className={`health-pill ${provider.last_health}`}>
                {HEALTH_LABEL[provider.last_health]}
              </span>
              <span>
                {provider.api_key_configured
                  ? "Key stored"
                  : providerNeedsApiKey(provider.kind)
                    ? "No key"
                    : "Runs on this computer"}
              </span>
              {!provider.enabled && <span>Switched off</span>}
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
              <button disabled={busy === provider.id} onClick={() => void test(provider)}>
                Test
              </button>
              <button onClick={() => beginEdit(provider)}>Edit</button>
              <button className="danger-link" onClick={() => void remove(provider)}>
                Remove
              </button>
            </div>

            {(said || provider.last_error) && (
              <p
                className={`inline-status ${(said ? said.bad : provider.last_health === "unhealthy") ? "error" : ""}`}
                role="status"
              >
                {said?.text || provider.last_error}
              </p>
            )}
          </article>
        );
      })}

      {editing && (
        <form
          key={opened}
          className="settings-card form-card"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            if (valid && !working) void save(Boolean(model.trim()));
          }}
        >
          <h3>{editing === "new" ? "Add a model provider" : `Edit ${name || "provider"}`}</h3>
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
            <input
              ref={focusFirst}
              value={name}
              maxLength={100}
              onChange={(event) => setName(event.target.value)}
            />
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
                placeholder={kind === "ollama" ? "Discover finds what is installed" : undefined}
                value={model}
                onChange={(event) => {
                  formGeneration.current += 1;
                  setModel(event.target.value);
                  applyMetadata(modelMetadata.find((item) => item.id === event.target.value));
                }}
              />
              <button
                type="button"
                disabled={working || (editing === "new" && !valid)}
                title={editing === "new" ? "Saves this profile, then lists its models" : undefined}
                onClick={() => void discoverFromForm()}
              >
                Discover
              </button>
            </span>
            <datalist id="provider-model-options">
              {models.map((item) => (
                <option value={item} key={item} />
              ))}
            </datalist>
          </label>

          <NumberRow
            label="Context window (tokens)"
            value={contextWindow}
            min={1024}
            max={10_000_000}
            onChange={setContextWindow}
          />
          <NumberRow
            label="Maximum output tokens"
            value={maxOutputTokens}
            min={1}
            max={1_000_000}
            onChange={setMaxOutputTokens}
          />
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
                  type="button"
                  disabled={!pullModel.trim() || pulling}
                  onClick={() => void startPull(editing)}
                >
                  Pull
                </button>
                {pulling && (
                  <button
                    type="button"
                    aria-label="Cancel the download"
                    onClick={() => void cancelPull()}
                  >
                    Cancel
                  </button>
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
                placeholder={storedKey ? "Stored. Type a new key to replace it." : undefined}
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
              type="button"
              className="quiet-action"
              onClick={() => {
                setEditing(null);
                setApiKey("");
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="secondary-action"
              disabled={!valid || working}
              onClick={() => void save(false)}
            >
              Save provider
            </button>
            <button
              type="submit"
              className="primary-action"
              disabled={!valid || !model.trim() || working}
            >
              Save and test
            </button>
          </div>

          {status[editing]?.text && (
            <p className={`inline-status ${status[editing].bad ? "error" : ""}`} role="status">
              {status[editing].text}
            </p>
          )}
        </form>
      )}
      {!editing && (
        <button className="add-card" onClick={beginAdd}>
          ＋ Add provider profile
        </button>
      )}
    </div>
  );
}
