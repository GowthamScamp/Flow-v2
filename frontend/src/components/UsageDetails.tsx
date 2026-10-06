import { useEffect, useState } from "react";
import { backend } from "../api/client";
import type { UsageReport, UsageTotals } from "../api/types";

export function usageLabel(totals: UsageTotals): string {
  const tokens = totals.total_tokens.toLocaleString();
  const estimate = totals.unknown_usage_calls
    ? ` + ≈ ${totals.estimated_tokens.toLocaleString()} estimated`
    : "";
  const cost = Number(totals.cost_usd);
  const dollars = Number.isFinite(cost) ? cost.toFixed(6) : "unknown";
  return `${totals.calls} call${totals.calls === 1 ? "" : "s"} · ${tokens}${estimate} tokens · ${totals.cost_estimated ? "≈ " : ""}$${dollars}${totals.unknown_cost_calls ? ` + ${totals.unknown_cost_calls} unpriced` : ""}`;
}

/** Loads bounded call detail on demand; report totals still include every call. */
export function UsageDetails({ runId }: { runId: string }) {
  const [open, setOpen] = useState(false);
  const [report, setReport] = useState<UsageReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!open) return;
    let current = true;
    setReport(null);
    setError(null);
    void backend.runUsage(runId).then(
      (result) => {
        if (current) setReport(result);
      },
      (reason: unknown) => {
        if (current) setError(reason instanceof Error ? reason.message : "Could not load usage.");
      },
    );
    return () => {
      current = false;
    };
  }, [open, runId, attempt]);
  return (
    <details className="usage-details" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Usage and cost</summary>
      {open && !report && !error && <p role="status">Loading usage…</p>}
      {error && (
        <p role="alert">
          {error} <button onClick={() => setAttempt((value) => value + 1)}>Retry</button>
        </p>
      )}
      {report && (
        <>
          <p>{usageLabel(report.totals)}</p>
          {!report.totals.calls && <p>No recorded model calls. Older runs have no ledger.</p>}
          {report.calls.map((call) => (
            <div key={call.id} className="usage-call">
              <strong>{call.model}</strong> · {call.purpose} · {call.outcome}
              <small>
                {call.duration_ms.toLocaleString()} ms · input{" "}
                {call.prompt_tokens ?? `≈ ${call.estimated_prompt_tokens}`} · output{" "}
                {call.completion_tokens ?? `≈ ${call.estimated_completion_tokens}`}
              </small>
              <small>
                {call.cost_usd === null
                  ? "Cost unknown"
                  : `${call.cost_estimated ? "≈ " : ""}$${Number(call.cost_usd).toFixed(6)}`}{" "}
                · pricing: {call.price_source}
              </small>
              {(call.cache_read_tokens !== null ||
                call.cache_write_tokens !== null ||
                call.reasoning_tokens !== null) && (
                <small>
                  Cache read {call.cache_read_tokens ?? "unknown"} · write{" "}
                  {call.cache_write_tokens ?? "unknown"} · reasoning{" "}
                  {call.reasoning_tokens ?? "unknown"}
                </small>
              )}
            </div>
          ))}
          {report.has_more && (
            <p>Showing the first {report.calls.length} calls; totals include all calls.</p>
          )}
          <button onClick={() => setAttempt((value) => value + 1)}>Refresh usage</button>
        </>
      )}
    </details>
  );
}
