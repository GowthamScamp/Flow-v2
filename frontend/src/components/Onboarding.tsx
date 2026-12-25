import { useCallback, useId, useState } from "react";
import { backend } from "../api/client";
import type { Bootstrap, PermissionMode, ProviderKind } from "../api/types";
import { folderName, sameFolder } from "../lib/folderPath";
import { PERMISSION_MODES } from "../lib/permissionModes";
import { providerHint } from "../lib/providerHints";
import { providerNeedsApiKey, providerPresets, providerTemplates } from "../providers";
import { FlowLogo } from "./brand/FlowLogo";
import { LicenseText } from "./LicenseText";
import { stopKeyLabel } from "./settings/StopKeyRow";

interface Props {
  bootstrap: Bootstrap;
  onComplete: () => Promise<void>;
}

export function Onboarding({ bootstrap, onComplete }: Props) {
  const initial = bootstrap.providers.find(
    (provider) => provider.id === bootstrap.settings.selected_provider_id,
  );
  const [step, setStep] = useState(0);
  const [kind, setKind] = useState<ProviderKind>(initial?.kind ?? "ollama");
  const [name, setName] = useState(initial?.name ?? providerPresets.ollama.name);
  const [baseUrl, setBaseUrl] = useState(initial?.base_url ?? providerPresets.ollama.url);
  const [model, setModel] = useState(initial?.model ?? providerPresets.ollama.model);
  const [apiKey, setApiKey] = useState("");
  const [models, setModels] = useState<string[]>([]);
  const modelOptionsId = useId();
  const [providerId, setProviderId] = useState<string | null>(initial?.id ?? null);
  const [workspacePath, setWorkspacePath] = useState("");
  const [workspaceName, setWorkspaceName] = useState("My project");
  const [workspaceId, setWorkspaceId] = useState<string | null>(
    bootstrap.settings.selected_workspace_id ?? bootstrap.workspaces[0]?.id ?? null,
  );
  const [permission, setPermission] = useState<PermissionMode>(() => {
    // Full auto is not offered here, so it is not carried in unseen either.
    const saved = bootstrap.settings.default_permission_mode;
    return PERMISSION_MODES.some((item) => item.id === saved) ? saved : "supervised";
  });
  const [message, setMessageState] = useState<{ text: string; bad: boolean } | null>(null);
  const setMessage = (text: string, bad = false) => setMessageState(text ? { text, bad } : null);
  const pickFolder = window.flowDesktop?.selectWorkspace;
  // The key is the desktop app's: in a browser only Stop is there.
  const stopKey = window.flowDesktop ? stopKeyLabel(bootstrap.settings.desktop.stop_key) : null;
  const [working, setWorking] = useState(false);
  const workspacePathId = useId();
  const workspaceChoiceId = useId();
  // Each step replaces the last, so the focus moves to its heading: the button
  // that was pressed is gone, and a screen reader would be left on nothing.
  const [moved, setMoved] = useState(false);
  const heading = useCallback(
    (node: HTMLHeadingElement | null) => {
      if (moved) node?.focus();
    },
    [moved],
  );
  function goTo(next: number) {
    setMessage("");
    setMoved(true);
    setStep(next);
  }
  // What the saved provider looks like, so the form can tell whether it holds
  // anything unsaved. The first step used to offer "Continue" beside "Save
  // provider", and Continue -- the prominent button -- quietly discarded a
  // freshly typed API key and model.
  const [savedForm, setSavedForm] = useState<string | null>(() =>
    initial ? formSignature(initial.kind, initial.name, initial.base_url, initial.model, "") : null,
  );
  const unsaved =
    providerId === null || formSignature(kind, name, baseUrl, model, apiKey) !== savedForm;

  function chooseProvider(next: ProviderKind) {
    const preset = providerPresets[next];
    const existing = bootstrap.providers.find((provider) => provider.kind === next);
    setKind(next);
    setProviderId(existing?.id ?? null);
    setName(existing?.name ?? preset.name);
    setBaseUrl(existing?.base_url ?? preset.url);
    setModel(existing?.model ?? preset.model);
    setSavedForm(
      existing ? formSignature(next, existing.name, existing.base_url, existing.model, "") : null,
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
        ...(apiKey.trim() ? { api_key: apiKey.trim() } : {}),
      };
      const saved = providerId
        ? await backend.updateProvider(providerId, value)
        : await backend.createProvider({ ...value, kind });
      setProviderId(saved.id);
      setApiKey("");
      setSavedForm(formSignature(kind, name, baseUrl, model, ""));
      setMessage("Saved.");
      return saved.id;
    } catch (error) {
      setMessage(errorText(error), true);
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
      const hint = result.ok ? "" : providerHint(result.code, "setup");
      setMessage(hint ? `${result.message} ${hint}` : result.message, !result.ok);
    } catch (error) {
      setMessage(errorText(error), true);
    } finally {
      setWorking(false);
    }
  }

  async function discoverModels() {
    const id = unsaved ? await saveProvider() : providerId;
    if (!id) return;
    setWorking(true);
    setMessage("Looking for models…");
    try {
      const found = await backend.models(id);
      setModels(found.map((item) => item.id));
      // Nothing chosen yet: start from one that is there.
      if (!model.trim() && found[0]) setModel(found[0].id);
      setMessage(
        found.length
          ? `Found ${found.length} model${found.length === 1 ? "" : "s"}. Choose one in Model.`
          : kind === "ollama"
            ? "Ollama has no models yet. Finish setup, then pull one in Settings → Providers & models."
            : "No models were returned.",
      );
    } catch (error) {
      setMessage(errorText(error), true);
    } finally {
      setWorking(false);
    }
  }

  async function saveAndContinue() {
    if (unsaved && !(await saveProvider())) return;
    goTo(1);
  }

  async function browseWorkspace() {
    const selected = await pickFolder?.();
    if (!selected) return;
    setWorkspacePath(selected);
    setWorkspaceName(folderName(selected) || "My project");
  }

  async function saveWorkspace() {
    const path = workspacePath.trim();
    if (workspaceId || !path) {
      goTo(2);
      return;
    }
    const known = bootstrap.workspaces.find((item) =>
      sameFolder(item.path, path, window.flowDesktop?.platform),
    );
    if (known) {
      setWorkspaceId(known.id);
      goTo(2);
      return;
    }
    setWorking(true);
    try {
      const created = await backend.createWorkspace({
        name: workspaceName.trim() || folderName(path) || "My project",
        path,
        permission_mode: permission,
        execution_profile: "no_exec",
        trusted: false,
        research_enabled: false,
      });
      setWorkspaceId(created.id);
      goTo(2);
    } catch (error) {
      setMessage(errorText(error), true);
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
      setMessage(errorText(error), true);
    } finally {
      setWorking(false);
    }
  }

  const keyStored = Boolean(
    bootstrap.providers.find((provider) => provider.id === providerId)?.api_key_configured,
  );
  const canSaveProvider = name.trim() && (!providerNeedsApiKey(kind) || keyStored || apiKey.trim());
  const shownMessage = message && <Status text={message.text} bad={message.bad} />;

  return (
    <main className="onboarding-shell">
      <section className="onboarding-card" aria-labelledby="onboarding-title">
        <div className="brand-lockup">
          <span className="brand-mark">
            <FlowLogo size={21} />
          </span>{" "}
          Flow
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
            <p className="eyebrow">Step 1 of 3 · Model</p>
            <h1 id="onboarding-title" ref={heading} tabIndex={-1}>
              Connect a model when you are ready
            </h1>
            <p className="muted">
              Run a model on this computer with Ollama, or use OpenRouter with an API key. You can
              skip this and set it up later in Settings.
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
                  <strong>{item.label}</strong>
                  <span>{item.description}</span>
                </button>
              ))}
            </div>
            <Field label="Profile name" value={name} onChange={setName} />
            {kind !== "openrouter" && (
              <Field label="Base URL" value={baseUrl} onChange={setBaseUrl} mono />
            )}
            <Field
              label="Model"
              value={model}
              onChange={setModel}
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
            {providerNeedsApiKey(kind) && (
              <Field
                label={`${providerPresets[kind].label} API key`}
                value={apiKey}
                onChange={setApiKey}
                secret
              />
            )}
            {kind === "ollama" && (
              <p className="muted onboarding-note">
                No Ollama yet? Install it from ollama.com. Flow starts it for you after that.
              </p>
            )}
            {shownMessage}
            <div className="button-row">
              <button
                className="quiet-action"
                disabled={working || (unsaved ? !canSaveProvider : !providerId)}
                onClick={() => void discoverModels()}
              >
                Discover models
              </button>
              <button className="quiet-action" disabled={working} onClick={() => goTo(1)}>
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
            <p className="eyebrow">Step 2 of 3 · Folder</p>
            <h1 id="onboarding-title" ref={heading} tabIndex={-1}>
              Open a project folder
            </h1>
            <p className="muted">
              Only Code needs one, to read and change a project&apos;s files. You can open a folder
              later.
            </p>
            {bootstrap.workspaces.length > 0 && (
              <div className="field-group">
                <label htmlFor={workspaceChoiceId}>Project</label>
                <select
                  id={workspaceChoiceId}
                  className="field-control"
                  value={workspaceId ?? ""}
                  onChange={(event) => setWorkspaceId(event.target.value || null)}
                >
                  <option value="">Another folder, or none yet</option>
                  {bootstrap.workspaces.map((item) => (
                    <option value={item.id} key={item.id}>
                      {item.name} · {item.path}
                    </option>
                  ))}
                </select>
              </div>
            )}
            {!workspaceId && (
              <>
                <Field label="Name" value={workspaceName} onChange={setWorkspaceName} />
                <div className="field-group">
                  <label htmlFor={workspacePathId}>Folder</label>
                  <div className="path-picker">
                    <input
                      id={workspacePathId}
                      value={workspacePath}
                      onChange={(event) => setWorkspacePath(event.target.value)}
                      placeholder={
                        pickFolder ? "Choose a project folder" : "The folder's full path"
                      }
                    />
                    {/* A browser has no folder picker to open. */}
                    {pickFolder && (
                      <button type="button" onClick={() => void browseWorkspace()}>
                        Browse…
                      </button>
                    )}
                  </div>
                </div>
              </>
            )}
            {shownMessage}
            <div className="button-row">
              <button className="quiet-action" disabled={working} onClick={() => goTo(0)}>
                Back
              </button>
              <button className="quiet-action" disabled={working} onClick={() => goTo(2)}>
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
            <p className="eyebrow">Step 3 of 3 · Permissions</p>
            <h1 id="onboarding-title" ref={heading} tabIndex={-1}>
              Choose how the coding agent may act
            </h1>
            <p className="muted">
              Edit is a good start: Flow reads freely, and asks before it changes a file, runs a
              command or goes online. You can change this for any session, beside its message box.
            </p>
            <div className="permission-list">
              {PERMISSION_MODES.map(({ id, label: title, description: copy }) => (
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
            {shownMessage}
            <div className="button-row">
              <button className="quiet-action" disabled={working} onClick={() => goTo(1)}>
                Back
              </button>
              <button className="primary-action" disabled={working} onClick={() => void finish()}>
                {working ? "Opening…" : "Open workbench"}
              </button>
            </div>
            <p className="onboarding-legal">
              Flow can work with the files, apps and commands on this computer, only where you allow
              it.{" "}
              {stopKey
                ? `${stopKey} stops everything it is doing, from any window; so does Stop, beside the message box.`
                : "Stop, beside the message box, ends what it is doing."}
            </p>
            <details className="onboarding-legal">
              <summary>
                Flow is open source under the MIT License. Read it here, or later in Settings →
                About &amp; license.
              </summary>
              <LicenseText />
            </details>
          </div>
        )}
      </section>
    </main>
  );
}

/** A comparable snapshot of the provider form, for detecting unsaved edits. */
function formSignature(
  kind: ProviderKind,
  name: string,
  baseUrl: string,
  model: string,
  apiKey: string,
): string {
  return JSON.stringify([
    kind,
    name,
    // OpenRouter's URL is fixed on save, so an edited field there is not a change.
    kind === "openrouter" ? "" : baseUrl,
    model,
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

function Status({ text, bad }: { text: string; bad: boolean }) {
  return (
    <div className={`setup-status ${bad ? "error" : ""}`} role={bad ? "alert" : "status"}>
      {text}
    </div>
  );
}

function errorText(cause: unknown): string {
  return cause instanceof Error ? cause.message : String(cause);
}
