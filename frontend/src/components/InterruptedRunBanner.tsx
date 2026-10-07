import { useState } from "react";
import { RotateCcw } from "lucide-react";
import { useRuns } from "../store/runs";
import { useSession } from "../store/session";

const RESUME_PROMPT =
  "open Friday closed while you were working on my last request. Continue that task from " +
  "where it stopped: first check what is already done, then finish the rest without " +
  "repeating completed steps.";

/**
 * Offers to continue a conversation whose last run was cut off because the app
 * closed or restarted (5.12). The run itself cannot be revived — its process
 * is gone — so Resume asks the agent to pick the task up again.
 */
export function InterruptedRunBanner() {
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const sendPrompt = useSession((state) => state.sendPrompt);
  const latest = useRuns((state) =>
    sessionId
      ? state.runs
          .filter((run) => run.session_id === sessionId)
          .sort((a, b) => b.started_at - a.started_at)[0]
      : undefined,
  );
  const [dismissed, setDismissed] = useState<string | null>(null);

  if (!latest || busy || latest.error_code !== "backend_restarted" || dismissed === latest.id) {
    return null;
  }
  return (
    <div className="interrupted-banner" role="status">
      <span>
        <strong>The last run was interrupted</strong>
        <small>open Friday closed before it finished. Files it changed so far are kept.</small>
      </span>
      <button
        className="primary-action compact"
        onClick={() => {
          setDismissed(latest.id);
          void sendPrompt(RESUME_PROMPT);
        }}
      >
        <RotateCcw aria-hidden size={13} />
        Resume
      </button>
      <button className="quiet-action compact" onClick={() => setDismissed(latest.id)}>
        Dismiss
      </button>
    </div>
  );
}
