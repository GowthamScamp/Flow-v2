import { RefreshCw } from "lucide-react";
import { useState } from "react";
import { backend } from "../api/client";
import type { Bootstrap } from "../api/types";
import { useApp } from "../store/app";
import { Tip } from "./Tip";

type Provider = Bootstrap["providers"][number];

/** What the model's state is, said plainly in three ways and one "none". */
export type RuntimeHealth = "ready" | "failed" | "unverified" | "unconfigured";

export function runtimeHealth(provider: Provider | undefined): RuntimeHealth {
  const configured = Boolean(
    provider?.enabled &&
    provider.model.trim() &&
    (provider.kind !== "openrouter" || provider.api_key_configured),
  );
  if (!configured) return "unconfigured";
  if (provider?.last_health === "healthy") return "ready";
  if (provider?.last_health === "unhealthy") return "failed";
  return "unverified";
}

/**
 * The sidebar's foot: which model new tasks use, where it runs, and whether
 * it answered the last check. It was the opening page's health pill; with no
 * opening page it lives where it is always in view.
 *
 * `last_health` is written only by an explicit test, so it records the last
 * check rather than the present. Testing is a click, never automatic: a test
 * streams a real reply, which costs a cloud key or a local model's memory.
 */
export function RuntimeRow({
  bootstrap,
  onOpenSettings,
}: {
  bootstrap: Bootstrap;
  onOpenSettings: (section?: string) => void;
}) {
  const refresh = useApp((state) => state.refresh);
  const provider = bootstrap.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );
  const health = runtimeHealth(provider);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState("");
  const where = provider?.kind === "openrouter" ? "Cloud" : "On this device";
  const detail = {
    ready: `${where} · ready`,
    failed: "Last check failed",
    unverified: `${where} · not checked yet`,
    unconfigured: "Choose a model in Settings",
  }[health];

  async function test() {
    if (!provider || testing) return;
    setTesting(true);
    setResult("");
    try {
      setResult((await backend.testProvider(provider.id)).message);
    } catch (error) {
      setResult(error instanceof Error ? error.message : String(error));
    } finally {
      setTesting(false);
      try {
        await refresh();
      } catch {
        /* the result above is what was asked for; a stale list can wait */
      }
    }
  }

  return (
    <div className={`runtime-row ${health}`}>
      <button
        type="button"
        className="runtime-row-open"
        onClick={() => onOpenSettings("providers")}
        aria-label={`Default model ${provider?.model || "not set"}, ${detail}. Open model settings.`}
      >
        <i aria-hidden />
        <span>
          <strong>{provider?.model || "No model"}</strong>
          <small>{testing ? "Checking…" : detail}</small>
        </span>
      </button>
      {health !== "unconfigured" && (
        <Tip label={testing ? "Checking the connection" : "Check the connection"}>
          <button
            type="button"
            className="icon-button runtime-row-test"
            onClick={() => void test()}
            disabled={testing}
            aria-label="Check the model connection"
          >
            <RefreshCw aria-hidden size={13} className={testing ? "spinning" : undefined} />
          </button>
        </Tip>
      )}
      {result && (
        <p className="runtime-row-result" role="status">
          {result}
        </p>
      )}
    </div>
  );
}
