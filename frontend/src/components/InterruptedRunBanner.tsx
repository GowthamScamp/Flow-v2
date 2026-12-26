import { useState } from "react";
import type { RunRecord } from "../api/types";
import { RotateCcw } from "lucide-react";
import { runMode } from "../lib/runStatus";
import { useRuns } from "../store/runs";
import { useSession } from "../store/session";

const RESUME_PROMPT =
  "Flow closed while you were working on my last request. Continue that task from " +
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
  const connected = useSession((state) => state.connected);
  const research = useSession((state) => state.mode === "research");
  const sendPrompt = useSession((state) => state.sendPrompt);
  const setResearch = useSession((state) => state.setResearch);
  const resumeResearch = useSession((state) => state.resumeResearch);
  const latest = useRuns((state) =>
    sessionId
      ? state.runs
          .filter((run) => run.session_id === sessionId)
          .sort((a, b) => b.started_at - a.started_at)[0]
      : undefined,
  );
  const [dismissed, setDismissed] = useState<string | null>(null);

  // Research carries on from its own offer above the composer; sent as a
  // question, "continue that task" would start a new run about those words.
  if (research) return null;
  if (!latest || busy || latest.error_code !== "backend_restarted" || dismissed === latest.id) {
    return null;
  }

  async function resume(run: RunRecord): Promise<void> {
    // Research goes on as research, with what it had found. Turning it on also
    // takes this banner away: research's own offer stands in for it.
    if (runMode(run) === "research") {
      if (await setResearch(true)) resumeResearch(run.id);
    } else if (await sendPrompt(RESUME_PROMPT)) {
      setDismissed(run.id);
    }
  }

  return (
    <div className="interrupted-banner" role="status">
      <span>
        <strong>The last run was interrupted</strong>
        <small>
          Flow closed before it finished.{" "}
          {runMode(latest) === "research"
            ? "What it has found so far is kept."
            : "Files it changed so far are kept."}
        </small>
      </span>
      <button
        className="primary-action compact"
        disabled={!connected}
        onClick={() => void resume(latest)}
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
