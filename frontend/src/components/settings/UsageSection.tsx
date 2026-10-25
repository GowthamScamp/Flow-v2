import { useEffect, useState, type ReactNode } from "react";
import { Cloud, Cpu } from "lucide-react";
import { backend } from "../../api/client";
import type { UsageBreakdown, UsageMode, UsagePeriod, UsageSummary } from "../../api/types";
import { useApp } from "../../store/app";
import { ErrorState, Skeleton } from "../ui/StateViews";
import { PricingOverrides } from "./PricingOverrides";
import type { DraftProps } from "./rows";

const PERIODS: { value: UsagePeriod; label: string }[] = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
  { value: "all", label: "All time" },
];

const MODE_LABELS: Record<UsageMode, string> = {
  chat: "Chat",
  coding: "Coding",
  research: "Research",
};

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });

function tokens(count: number): string {
  return `${compact.format(count)} token${count === 1 ? "" : "s"}`;
}

function requests(count: number): string {
  return `${count.toLocaleString()} request${count === 1 ? "" : "s"}`;
}

function dollars(value: string): string {
  const amount = Number(value);
  if (!Number.isFinite(amount)) return "unknown";
  return `$${amount.toFixed(amount > 0 && amount < 0.01 ? 4 : 2)}`;
}

/**
 * Settings → Usage: how much each mode used, on this computer and through an
 * API, as two breakdowns that are never added together. Usage and cost left
 * the conversation; this is the one place they are read.
 */
export function UsageSection({ draft, setDraft }: DraftProps) {
  const providers = useApp((state) => state.bootstrap?.providers);
  const [period, setPeriod] = useState<UsagePeriod>("30d");
  const [summary, setSummary] = useState<UsageSummary | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let current = true;
    setError("");
    backend.usageSummary(period).then(
      (next) => {
        if (current) setSummary(next);
      },
      (cause: unknown) => {
        if (current) setError(cause instanceof Error ? cause.message : String(cause));
      },
    );
    return () => {
      current = false;
    };
  }, [period, attempt]);

  return (
    <div className="settings-stack">
      <div className="usage-periods" role="group" aria-label="Period">
        {PERIODS.map((item) => (
          <button
            key={item.value}
            type="button"
            aria-pressed={period === item.value}
            onClick={() => setPeriod(item.value)}
          >
            {item.label}
          </button>
        ))}
      </div>
      {error ? (
        <ErrorState
          title="Usage could not be read"
          detail={error}
          onRetry={() => setAttempt((value) => value + 1)}
        />
      ) : !summary ? (
        <Skeleton rows={4} label="Loading usage" />
      ) : (
        <div className="usage-cards" aria-busy={summary.period !== period || undefined}>
          <UsageCard
            title="Ollama"
            subtitle="On this computer"
            icon={<Cpu aria-hidden size={16} />}
            breakdown={summary.local}
            empty="No local model has answered in this period."
          />
          <UsageCard
            title="API"
            subtitle="OpenRouter"
            icon={<Cloud aria-hidden size={16} />}
            breakdown={summary.api}
            empty="No API model has answered in this period."
            cost
          />
        </div>
      )}
      <p className="usage-note">
        Shares are of each card&apos;s own tokens: local and API usage are never added together.
        Usage counts the conversations kept on this computer, so deleting one removes its usage.
        {summary && summary.unattributed_calls > 0
          ? ` ${requests(summary.unattributed_calls)} from removed providers are not counted.`
          : ""}
      </p>
      <PricingOverrides draft={draft} setDraft={setDraft} providers={providers ?? []} />
    </div>
  );
}

function UsageCard({
  title,
  subtitle,
  icon,
  breakdown,
  empty,
  cost = false,
}: {
  title: string;
  subtitle: string;
  icon: ReactNode;
  breakdown: UsageBreakdown;
  empty: string;
  cost?: boolean;
}) {
  const headingId = `usage-${title.toLowerCase()}`;
  return (
    <section className="usage-card" aria-labelledby={headingId}>
      <header>
        <span className="usage-card-icon">{icon}</span>
        <span>
          <h3 id={headingId}>{title}</h3>
          <small>{subtitle}</small>
        </span>
      </header>
      {breakdown.calls === 0 ? (
        <p className="usage-empty">{empty}</p>
      ) : (
        <>
          <p className="usage-total">
            <strong>{tokens(breakdown.tokens)}</strong>
            <span>{requests(breakdown.calls)}</span>
            {cost && <span>{dollars(breakdown.cost_usd)}</span>}
          </p>
          <ul className="usage-modes">
            {breakdown.modes.map((item) => (
              <li key={item.mode}>
                <span className="usage-mode-name">{MODE_LABELS[item.mode]}</span>
                <span className="usage-bar" aria-hidden>
                  <span style={{ width: `${item.percent}%` }} />
                </span>
                <strong className="usage-percent">{item.percent}%</strong>
                <small className="usage-mode-detail">
                  {tokens(item.tokens)} · {requests(item.calls)}
                </small>
              </li>
            ))}
          </ul>
          {(breakdown.estimated_tokens > 0 || (cost && breakdown.unknown_cost_calls > 0)) && (
            <p className="usage-footnote">
              {breakdown.estimated_tokens > 0 &&
                `About ${tokens(breakdown.estimated_tokens)} are estimates: the provider did not report them. `}
              {cost &&
                breakdown.unknown_cost_calls > 0 &&
                `${requests(breakdown.unknown_cost_calls)} had no known price.`}
            </p>
          )}
        </>
      )}
    </section>
  );
}
