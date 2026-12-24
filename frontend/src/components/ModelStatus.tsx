import * as Popover from "@radix-ui/react-popover";
import { useEffect } from "react";
import type { LocalModelSettings, ModelRuntimeStatus, ProviderProfile } from "../api/types";
import { runsInCloud } from "../providers";
import { useModelRuntime } from "../store/modelRuntime";
import { useSession } from "../store/session";

interface Props {
  /** The conversation's model, or the selected one before a conversation exists. */
  provider: ProviderProfile | undefined;
  /** The model the session reports, shown until the runtime answers. */
  label: string;
  healthy: boolean;
  keepLoaded: LocalModelSettings["keep_loaded"];
  useIntegratedGpu: boolean;
  onOpenSettings: () => void;
}

type Tone = "ok" | "busy" | "idle" | "bad";

const KEPT: Record<LocalModelSettings["keep_loaded"], string> = {
  until_close: "Until Flow closes",
  until_unloaded: "Until you unload it",
  "30m": "30 minutes after its last use",
  "5m": "5 minutes after its last use",
};

/** How fast to ask again: every second while something is changing. */
const FAST_POLL_MS = 1_000;
const SLOW_POLL_MS = 30_000;

export function formatBytes(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  return `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`;
}

/** Where the loaded model runs, from Ollama's own split of its memory. */
export function processorOf(status: ModelRuntimeStatus): string | null {
  const size = status.size_bytes ?? 0;
  const vram = status.vram_bytes ?? 0;
  if (!size) return null;
  if (vram <= 0) return "CPU";
  if (vram >= size) return "GPU";
  return `${Math.round((vram / size) * 100)}% GPU, the rest CPU`;
}

/**
 * The model chip in the top bar (ADR-036): whether the local model is running,
 * loading or in memory, with Load and Unload a click away. A turn's own
 * report of starting Ollama or loading the model shows here at once, ahead
 * of the next poll.
 */
export function ModelStatus({
  provider,
  label,
  healthy,
  keepLoaded,
  useIntegratedGpu,
  onOpenSettings,
}: Props) {
  const providerId = provider?.id ?? null;
  const { status, pending, error, track, refresh, load, unload } = useModelRuntime();
  const busyTurn = useSession((s) => s.busy);
  const turnModel = useSession((s) => s.modelStatus);
  // Loading, unloading and memory are this computer's; a cloud model has none.
  const local = provider !== undefined && !runsInCloud(provider);
  const service = provider?.kind === "ollama" ? "Ollama" : "OpenRouter";

  useEffect(() => {
    track(providerId);
  }, [providerId, track]);

  const turnState = busyTurn ? turnModel?.state : undefined;
  const state = turnState === "starting" || turnState === "loading" ? turnState : status?.state;
  const changing = pending !== null || state === "starting" || state === "loading";

  useEffect(() => {
    if (!providerId || !local) return;
    const timer = window.setInterval(() => void refresh(), changing ? FAST_POLL_MS : SLOW_POLL_MS);
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [providerId, local, changing, refresh]);

  // A turn that just finished loading the model: show it as loaded now.
  useEffect(() => {
    if (turnModel?.state === "ready") void refresh();
  }, [turnModel?.state, refresh]);

  if (!provider) {
    return (
      <button className="model-status idle" onClick={onOpenSettings}>
        <span className="model-status-dot" aria-hidden />
        <span className="provider-label">No model</span>
      </button>
    );
  }

  const model = provider.model || "no model selected";
  let tone: Tone = "idle";
  let text = label;
  if (!local) {
    tone = healthy ? "ok" : "idle";
  } else if (pending === "unload") {
    tone = "busy";
    text = "Unloading…";
  } else if (state === "starting") {
    tone = "busy";
    text = "Starting Ollama…";
  } else if (state === "loading" || pending === "load") {
    tone = "busy";
    text = `Loading ${model}…`;
  } else if (state === "ready") {
    tone = "ok";
    text = model;
  } else if (state === "unloaded") {
    text = `${model} · not loaded`;
  } else if (state === "offline") {
    tone = "bad";
    text = "Ollama is not running";
  } else if (state === "error") {
    tone = "bad";
    text = "Model failed to load";
  }

  const processor = status ? processorOf(status) : null;
  let message: string | null | undefined = null;
  if (!local) {
    message =
      service === "Ollama"
        ? "Runs in Ollama's cloud: what you send to it leaves this computer."
        : "Runs in the cloud on OpenRouter: what you send to it leaves this computer.";
  } else if (busyTurn && turnModel && turnModel.state !== "ready") message = turnModel.message;
  else if (status && status.state !== "ready") message = status.message;

  return (
    <Popover.Root>
      <Popover.Trigger asChild>
        <button className={`model-status ${tone}`} aria-label={`Model: ${text}`}>
          <span className="model-status-dot" aria-hidden />
          <span className="provider-label">{text}</span>
        </button>
      </Popover.Trigger>
      <span className="sr-only" role="status" aria-live="polite">
        {tone === "busy" ? text : ""}
      </span>
      <Popover.Portal>
        <Popover.Content
          className="model-status-card"
          align="end"
          sideOffset={6}
          aria-label="Model status"
        >
          <header>
            <strong>{model}</strong>
            <small>{local ? "Ollama · on this computer" : `${service} · cloud`}</small>
          </header>
          {message && <p className="model-status-message">{message}</p>}
          {error && <p className="model-status-message error">{error}</p>}
          {local && state === "ready" && status && (
            <dl>
              {status.size_bytes ? (
                <div>
                  <dt>Memory</dt>
                  <dd>{formatBytes(status.size_bytes)}</dd>
                </div>
              ) : null}
              {processor && (
                <div>
                  <dt>Runs on</dt>
                  <dd>{processor}</dd>
                </div>
              )}
              {status.context_length ? (
                <div>
                  <dt>Context</dt>
                  <dd>{status.context_length.toLocaleString()} tokens</dd>
                </div>
              ) : null}
              <div>
                <dt>Kept loaded</dt>
                <dd>{KEPT[keepLoaded]}</dd>
              </div>
            </dl>
          )}
          {local &&
            state === "ready" &&
            processor === "CPU" &&
            useIntegratedGpu &&
            status &&
            !status.managed && (
              <p className="model-status-tip">
                This Ollama was started outside Flow, so it reads on the CPU. When Flow starts
                Ollama itself it uses an integrated GPU, which on an Intel Arc reads prompts about
                four times as fast: quit the Ollama app, then choose Load now.
              </p>
            )}
          <div className="model-status-actions">
            {local && (state === "ready" || state === "loading") && (
              <button onClick={() => void unload()} disabled={pending !== null || busyTurn}>
                Unload from memory
              </button>
            )}
            {local && state !== "ready" && state !== "loading" && state !== "starting" && (
              <button
                className="primary-action"
                onClick={() => void load()}
                disabled={pending !== null || !provider.model}
              >
                Load now
              </button>
            )}
            <button className="quiet-action" onClick={onOpenSettings}>
              Model settings
            </button>
          </div>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
