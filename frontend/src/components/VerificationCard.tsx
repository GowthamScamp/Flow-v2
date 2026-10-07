import { CheckCircle2, CircleSlash, LoaderCircle, XCircle } from "lucide-react";
import type { VerificationItem } from "../store/session";

const HEADLINE: Record<VerificationItem["status"], string> = {
  running: "Running the project's checks…",
  passed: "The project's checks pass",
  failed: "Some checks failed; the agent is fixing them",
  skipped: "The project's checks did not run",
};

/** The project's own checks, run after the agent edited files (5.5). */
export function VerificationCard({ item }: { item: VerificationItem }) {
  const Icon =
    item.status === "running"
      ? LoaderCircle
      : item.status === "passed"
        ? CheckCircle2
        : item.status === "failed"
          ? XCircle
          : CircleSlash;
  return (
    <section
      className={`verification-card verification-${item.status}`}
      aria-label={`Automatic verification, round ${item.round}`}
      aria-busy={item.status === "running"}
    >
      <header>
        <Icon aria-hidden size={14} className={item.status === "running" ? "spin" : undefined} />
        <strong>{HEADLINE[item.status]}</strong>
        {item.round > 1 && <small>round {item.round}</small>}
      </header>
      {item.reason && <p>{item.reason}</p>}
      <ul>
        {item.checks.map((check) => (
          <li key={check.command} className={check.ok === false ? "failed" : undefined}>
            <code>{check.command}</code>
            {check.ok === true && <span>passed</span>}
            {check.ok === false && (
              <span>{check.timed_out ? "timed out" : `exit ${check.exit_code ?? "?"}`}</span>
            )}
            {check.ok === false && check.output && (
              <details>
                <summary>Output</summary>
                <pre>{check.output}</pre>
              </details>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
