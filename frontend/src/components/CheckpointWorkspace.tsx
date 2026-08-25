import { useState } from "react";
import { backend } from "../api/client";
import { useSession } from "../store/session";
import { useConfirm } from "./ConfirmDialog";
import { DiffView } from "./DiffView";

/**
 * Reviewed file changes for the session. Every approved agent write leaves a
 * hash-checked checkpoint, so a change can be inspected and reverted here
 * without trusting the model to undo its own edit.
 */
export function CheckpointWorkspace({ sessionId }: { sessionId: string | null }) {
  const checkpoints = useSession((state) => state.artifacts).filter(
    (item) => item.kind === "file_checkpoint"
  );
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [reverting, setReverting] = useState(false);
  const confirm = useConfirm();
  const current = checkpoints.find((item) => item.id === selected) ?? checkpoints[0] ?? null;

  async function revert() {
    if (!sessionId || !current || current.metadata.reverted === true || reverting) return;
    const path = String(current.metadata.path ?? current.title);
    const removesFile = current.metadata.before_exists === false;
    if (
      !(await confirm({
        title: `${removesFile ? "Remove" : "Restore"} ${path} from this checkpoint?`,
        body: "Later changes to this file will cause a safe conflict instead of being overwritten.",
        confirmLabel: removesFile ? "Remove file" : "Restore file",
        tone: "danger",
      }))
    ) {
      return;
    }
    setStatus("Reverting checkpoint…");
    setReverting(true);
    try {
      const result = await backend.revertCheckpoint(sessionId, current.id);
      useSession.setState((state) => ({
        artifacts: state.artifacts.map((item) =>
          item.id === current.id ? { ...item, metadata: result.metadata } : item
        ),
      }));
      window.dispatchEvent(new CustomEvent("friday:file-reverted", { detail: result }));
      setStatus(result.deleted ? `Removed ${result.path}.` : `Restored ${result.path}.`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setReverting(false);
    }
  }

  if (!current) {
    return (
      <div className="artifact-empty">
        <div className="artifact-glyph">±</div>
        <h2>No changed files</h2>
        <p>Approved agent writes create durable, hash-checked checkpoints here.</p>
      </div>
    );
  }

  const diff = String(current.metadata.diff ?? "");
  return (
    <div className="checkpoint-workspace">
      <aside className="checkpoint-list">
        <header>
          Session changes <span>{checkpoints.length}</span>
        </header>
        {checkpoints.map((item) => (
          <button
            key={item.id}
            className={item.id === current.id ? "active" : ""}
            onClick={() => {
              setSelected(item.id);
              setStatus("");
            }}
          >
            <strong>{String(item.metadata.path ?? item.title)}</strong>
            <small>{item.metadata.reverted ? "reverted" : "checkpoint ready"}</small>
          </button>
        ))}
      </aside>
      <section className="checkpoint-detail">
        <header>
          <div>
            <strong>{String(current.metadata.path ?? current.title)}</strong>
            <small>{String(current.metadata.after_sha256 ?? "")}</small>
          </div>
          <button
            disabled={current.metadata.reverted === true || !sessionId || reverting}
            onClick={() => void revert()}
          >
            {current.metadata.reverted ? "Reverted" : reverting ? "Reverting…" : "Revert file"}
          </button>
        </header>
        <div className="checkpoint-diff">
          {diff ? <DiffView diff={diff} /> : <p>No textual diff was recorded.</p>}
        </div>
        {status && (
          <div className="editor-status" role="status">
            {status}
          </div>
        )}
      </section>
    </div>
  );
}
