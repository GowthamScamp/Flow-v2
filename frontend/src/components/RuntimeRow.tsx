import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import type { Bootstrap } from "../api/types";
import { useModelCheck } from "../hooks/useModelCheck";
import { runsInCloud } from "../providers";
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
 * `last_health` is written only by an explicit check (`useModelCheck`), so it
 * records the last check rather than the present.
 */
export function RuntimeRow({
  bootstrap,
  onOpenSettings,
}: {
  bootstrap: Bootstrap;
  onOpenSettings: (section?: string) => void;
}) {
  const provider = bootstrap.providers.find(
    (item) => item.id === bootstrap.settings.selected_provider_id,
  );
  const health = runtimeHealth(provider);
  const { checking: testing, result, check: test } = useModelCheck(provider?.id);
  // The answer floats over the list above it, so it goes once it has been read;
  // the row itself keeps saying how the last check went.
  const [shown, setShown] = useState(false);
  useEffect(() => {
    setShown(result !== null);
    if (!result) return;
    const timer = window.setTimeout(() => setShown(false), result.ok ? 6_000 : 20_000);
    return () => window.clearTimeout(timer);
  }, [result]);
  const where = provider && runsInCloud(provider) ? "Cloud" : "On this device";
  const detail = {
    ready: `${where} · ready`,
    failed: "Last check failed",
    unverified: `${where} · not checked yet`,
    unconfigured: "Choose a model in Settings",
  }[health];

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
      {result && shown && (
        <p className="runtime-row-result" role="status">
          {result.message}
        </p>
      )}
    </div>
  );
}
