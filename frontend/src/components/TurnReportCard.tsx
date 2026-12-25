import { useState } from "react";
import { FileDiff, Redo2, Undo2 } from "lucide-react";
import { backend } from "../api/client";
import {
  nothingToDo,
  rollbackOutcome,
  rollbackSummary,
  withoutRollback,
  withRollback,
  type RollbackOutcome,
} from "../lib/rollback";
import { useSession, type TurnReportItem } from "../store/session";
import { useConfirm } from "./ConfirmDialog";

const CHECKS: Record<string, string> = {
  passed: "checks pass",
  failed: "checks failing",
  already_failing: "nothing new failing",
  skipped: "checks did not run",
};

/**
 * What a turn really changed, from the snapshots either side of it, not from what the
 * model said it did. Everything here is counted by the app.
 */
export function TurnReportCard({ item }: { item: TurnReportItem }) {
  const sessionId = useSession((state) => state.sessionId);
  const busy = useSession((state) => state.busy);
  const confirm = useConfirm();
  const [working, setWorking] = useState(false);
  const [status, setStatus] = useState("");
  const [undone, setUndone] = useState(false);
  // The Changes tab rolls the same turn back, and undoes it, so its record comes
  // first. A turn that has just ended is not in the list yet.
  const record = useSession((state) =>
    state.artifacts.find((artifact) => artifact.id === `turn-${item.runId}`),
  );
  const rolledBack = record ? Boolean(record.metadata.rolled_back_at) : undone;

  async function undo() {
    if (!sessionId || working) return;
    setWorking(true);
    setStatus("Checking what would change…");
    try {
      const preview = rolledBack
        ? await backend.previewUndoRollback(sessionId, item.runId)
        : await backend.previewRollback(sessionId, item.runId);
      setStatus("");
      if (!rolledBack && preview.restore.length === 0 && preview.remove.length === 0) {
        setStatus(
          nothingToDo(
            "Nothing to undo: the workspace already matches how it was before this turn.",
            preview,
          ),
        );
        return;
      }
      if (
        !(await confirm({
          title: rolledBack ? "Undo the roll back?" : "Undo this turn's changes?",
          body: rollbackSummary(preview, rolledBack),
          confirmLabel: rolledBack ? "Undo roll back" : "Undo changes",
          tone: "danger",
        }))
      ) {
        return;
      }
      let result: RollbackOutcome;
      // The Changes tab lists the same turn; it reads these.
      if (rolledBack) {
        const undoneNow = await backend.undoRollback(sessionId, item.runId);
        useSession.setState((state) => ({
          artifacts: withoutRollback(state.artifacts, item.runId, undoneNow.undo_commit),
        }));
        result = undoneNow;
      } else {
        const done = await backend.rollbackTurn(sessionId, item.runId);
        useSession.setState((state) => ({
          artifacts: withRollback(state.artifacts, item.runId, done.undo_commit),
        }));
        result = done;
      }
      window.dispatchEvent(new CustomEvent("flow:file-reverted", { detail: result }));
      // No file changed: not rolled back. More to undo: still rolled back.
      setUndone(rolledBack ? Boolean(result.undo_commit) : result.undo_commit !== null);
      setStatus(rollbackOutcome(rolledBack ? "Roll back undone" : "Undone", result, rolledBack));
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setWorking(false);
    }
  }

  const checks = item.checks ? CHECKS[item.checks] : undefined;
  const more = item.fileCount - item.files.length;
  return (
    <section className="turn-report" aria-label="What this turn changed">
      <header>
        <FileDiff aria-hidden size={14} />
        <strong>
          {item.fileCount} file{item.fileCount === 1 ? "" : "s"} changed
        </strong>
        <span className="turn-report-count">
          +{item.added} −{item.removed}
        </span>
        {checks && <span className={`turn-report-checks ${item.checks}`}>{checks}</span>}
        <button
          type="button"
          className="quiet-action"
          disabled={busy || working}
          onClick={() => void undo()}
        >
          {rolledBack ? <Redo2 aria-hidden size={13} /> : <Undo2 aria-hidden size={13} />}
          {rolledBack ? "Undo roll back" : "Undo"}
        </button>
      </header>
      <details>
        <summary>Files</summary>
        <ul>
          {item.files.map((file) => (
            <li key={file.path}>
              <code>{file.path}</code>
              <span>
                {file.added === null || file.removed === null
                  ? "binary"
                  : `+${file.added} −${file.removed}`}
              </span>
            </li>
          ))}
          {more > 0 && <li>and {more} more</li>}
        </ul>
      </details>
      {status && <p role="status">{status}</p>}
    </section>
  );
}
