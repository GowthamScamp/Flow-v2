import { CheckCircle2, CircleSlash, LoaderCircle, XCircle } from "lucide-react";
import { useSession, type VerificationItem } from "../store/session";

const HEADLINE: Record<Exclude<VerificationItem["status"], "failed">, string> = {
  running: "Running the project's checks…",
  passed: "The project's checks pass",
  already_failing: "Nothing new failed; some checks were failing before this work",
  skipped: "The project's checks did not run",
};

/**
 * What a failed round means now. The agent is only fixing them while the run
 * goes on: after the last round the run ends, and a card still saying "the
 * agent is fixing them" promised work that nobody was doing.
 */
function failedHeadline(checkedAgain: boolean, busy: boolean): string {
  if (checkedAgain) return "Some checks failed; the agent worked on them";
  return busy ? "Some checks failed; the agent is fixing them" : "Some checks still fail";
}

/** The project's own checks, run after the agent edited files (5.5). */
export function VerificationCard({ item }: { item: VerificationItem }) {
  const busy = useSession((state) => state.busy);
  const checkedAgain = useSession((state) => {
    const at = state.timeline.findIndex((entry) => entry.id === item.id);
    return at >= 0 && state.timeline.slice(at + 1).some((entry) => entry.kind === "verification");
  });
  const Icon =
    item.status === "running"
      ? LoaderCircle
      : item.status === "passed" || item.status === "already_failing"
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
        <strong>
          {item.status === "failed" ? failedHeadline(checkedAgain, busy) : HEADLINE[item.status]}
        </strong>
        {item.round > 1 && <small>round {item.round}</small>}
      </header>
      {item.reason && <p>{item.reason}</p>}
      <ul>
        {item.checks.map((check) => (
          <li key={check.command} className={check.ok === false ? "failed" : undefined}>
            <code>{check.command}</code>
            {check.ok === true && <span>passed</span>}
            {check.ok === false && (
              <span>
                {check.pre_existing
                  ? "failing before this work"
                  : check.timed_out
                    ? "timed out"
                    : typeof check.exit_code === "number"
                      ? `failed (exit code ${check.exit_code})`
                      : "failed"}
              </span>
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
