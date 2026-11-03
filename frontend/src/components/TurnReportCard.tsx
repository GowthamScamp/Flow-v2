import { useState } from "react";
import { FileDiff, Undo2 } from "lucide-react";
import { backend } from "../api/client";
import { rollbackSummary } from "../lib/rollback";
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

  async function undo() {
    if (!sessionId || working) return;
    setWorking(true);
    setStatus("Checking what would change…");
    try {
      const preview = await backend.previewRollback(sessionId, item.runId);
      setStatus("");
      if (preview.restore.length === 0 && preview.remove.length === 0) {
        setStatus("Nothing to undo: the workspace already matches how it was before this turn.");
        return;
      }
      if (
        !(await confirm({
          title: "Undo this turn's changes?",
          body: rollbackSummary(preview),
          confirmLabel: "Undo changes",
          tone: "danger",
        }))
      ) {
        return;
      }
      const result = await backend.rollbackTurn(sessionId, item.runId);
      window.dispatchEvent(new CustomEvent("flow:file-reverted", { detail: result }));
      setUndone(true);
      setStatus(
        `Undone: ${result.restored} file${result.restored === 1 ? "" : "s"} restored` +
          (result.removed.length ? `, ${result.removed.length} removed.` : "."),
      );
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
          disabled={busy || working || undone}
          onClick={() => void undo()}
        >
          <Undo2 aria-hidden size={13} />
          Undo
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
