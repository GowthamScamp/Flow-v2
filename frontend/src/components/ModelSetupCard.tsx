import { useModelCheck } from "../hooks/useModelCheck";
import { useApp } from "../store/app";
import { runtimeHealth } from "./RuntimeRow";

/**
 * The new-task screen's card when no model is ready (UX.md §4.1, §7): it says
 * why, and offers the step that fixes it, rather than sending every case to
 * Settings. Ollama not answering gets "Start Ollama" -- the backend starts the
 * server as part of the check when Settings allows it -- and a way to a cloud
 * model instead.
 */
export function ModelSetupCard({
  onOpenSettings,
}: {
  onOpenSettings?: (section?: string) => void;
}) {
  const bootstrap = useApp((state) => state.bootstrap);
  const provider = bootstrap?.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );
  const health = runtimeHealth(provider);
  const { checking, result, check } = useModelCheck(provider?.id);
  const openModels = onOpenSettings ? () => onOpenSettings("providers") : undefined;

  let title = "No model is ready yet";
  let detail = "Run one on this computer with Ollama, or use OpenRouter with an API key.";
  let action: { label: string; busyLabel: string; run: () => void } | null = null;
  let other: { label: string; run: () => void } | null = null;

  if (provider && health === "unconfigured") {
    if (provider.kind === "openrouter" && provider.enabled && !provider.api_key_configured) {
      title = "OpenRouter needs an API key";
      detail = "Add your key, or run a model on this computer with Ollama.";
      if (openModels) action = { label: "Add the key", busyLabel: "", run: openModels };
    }
  } else if (provider && health === "failed") {
    if (provider.kind === "ollama") {
      const canStart = bootstrap?.settings.local_models?.start_ollama !== false;
      title = "Ollama isn't answering";
      detail = canStart
        ? `Flow can start it on this computer and check ${provider.model} again.`
        : `Start Ollama, then check ${provider.model} again.`;
      action = {
        label: canStart ? "Start Ollama" : "Check again",
        busyLabel: canStart ? "Starting…" : "Checking…",
        run: () => void check(),
      };
      if (openModels) other = { label: "Use a cloud model", run: openModels };
    } else {
      title = `${provider.name} didn't answer the last check`;
      detail = "Check the key and the connection, then try again.";
      action = { label: "Check again", busyLabel: "Checking…", run: () => void check() };
      if (openModels) other = { label: "Model settings", run: openModels };
    }
  } else if (provider && health === "unverified") {
    title = `Check ${provider.model} before the first task`;
    detail = "Flow sends it one short message to make sure it answers.";
    action = { label: "Check the model", busyLabel: "Checking…", run: () => void check() };
    if (openModels) other = { label: "Model settings", run: openModels };
  }

  if (!action && openModels) {
    action = { label: "Set up a model", busyLabel: "", run: openModels };
  }

  return (
    <div className="home-setup" role="status">
      <span>
        <strong>{title}</strong>
        <small>{result && !result.ok ? result.message : detail}</small>
      </span>
      {(action || other) && (
        <span className="home-setup-actions">
          {other && (
            <button className="secondary-action" onClick={other.run} disabled={checking}>
              {other.label}
            </button>
          )}
          {action && (
            <button className="primary-action" onClick={action.run} disabled={checking}>
              {checking ? action.busyLabel : action.label}
            </button>
          )}
        </span>
      )}
    </div>
  );
}
