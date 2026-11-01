import { useMemo, useState } from "react";
import { Undo2 } from "lucide-react";
import { backend } from "../api/client";
import type { ArtifactRecord } from "../api/types";
import { useSession } from "../store/session";
import { useConfirm } from "./ConfirmDialog";
import { DiffView } from "./DiffView";

/**
 * Reviewed file changes for the session. Every approved agent write leaves a
 * hash-checked checkpoint, so a change can be inspected and reverted here
 * without trusting the model to undo its own edit.
 *
 * Checkpoints are grouped by the turn that produced them. A single turn
 * routinely edits four or five files, and undoing it one file at a time is both
 * tedious and easy to leave half-done — a workspace left between two states is
 * worse than either.
 */

/** Checkpoints of one turn, newest first. */
interface Turn {
  runId: string | null;
  items: ArtifactRecord[];
}

function groupByTurn(checkpoints: ArtifactRecord[]): Turn[] {
  const turns: Turn[] = [];
  // Creation order, newest first. The list arrives ordered by last *update*,
  // and a revert re-saves its checkpoint, so after a reload a reverted file
  // would sit above newer turns and split its own turn in two.
  const ordered = [...checkpoints].sort((a, b) => b.created_at - a.created_at);
  for (const item of ordered) {
    const last = turns[turns.length - 1];
    // Checkpoints arrive in order, so a run change starts a new group. Grouping
    // into a map keyed by run id would instead merge two separate visits to the
    // same run, which is not what "this turn" means to the reader.
    if (last && last.runId === item.run_id) last.items.push(item);
    else turns.push({ runId: item.run_id, items: [item] });
  }
  return turns;
}

function fileCount(count: number): string {
  return `${count} file${count === 1 ? "" : "s"}`;
}

/** What a rollback will do, led by what the user stands to lose. */
function rollbackSummary(preview: {
  restore: string[];
  remove: string[];
  changed_since: string[];
}): string {
  const parts: string[] = [];
  if (preview.changed_since.length > 0) {
    const shown = preview.changed_since.slice(0, 5).join(", ");
    const more = preview.changed_since.length - 5;
    parts.push(
      `Changed since this turn ended, and lost if you roll back: ${shown}${more > 0 ? ` and ${more} more` : ""}.`,
    );
  }
  const actions: string[] = [];
  if (preview.restore.length > 0) actions.push(`${fileCount(preview.restore.length)} restored`);
  if (preview.remove.length > 0) actions.push(`${fileCount(preview.remove.length)} removed`);
  parts.push(`The workspace returns to how it was before the turn: ${actions.join(", ")}.`);
  parts.push("Files ignored by .gitignore are not touched.");
  return parts.join(" ");
}

export function CheckpointWorkspace({ sessionId }: { sessionId: string | null }) {
  const artifacts = useSession((state) => state.artifacts);
  const checkpoints = artifacts.filter((item) => item.kind === "file_checkpoint");
  // Runs with a whole-workspace snapshot that has not been rolled back yet.
  const snapshotRuns = new Set(
    artifacts
      .filter((item) => item.kind === "turn_checkpoint" && !item.metadata.rolled_back_at)
      .map((item) => item.run_id ?? ""),
  );
  const [selected, setSelected] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [reverting, setReverting] = useState(false);
  const confirm = useConfirm();
  const turns = useMemo(() => groupByTurn(checkpoints), [checkpoints]);
  const current = checkpoints.find((item) => item.id === selected) ?? turns[0]?.items[0] ?? null;

  /** Apply one revert and fold the result back into the session's artifacts. */
  async function revertOne(checkpoint: ArtifactRecord) {
    if (!sessionId) throw new Error("This session is no longer active.");
    const result = await backend.revertCheckpoint(sessionId, checkpoint.id);
    useSession.setState((state) => ({
      artifacts: state.artifacts.map((item) =>
        item.id === checkpoint.id ? { ...item, metadata: result.metadata } : item,
      ),
    }));
    window.dispatchEvent(new CustomEvent("flow:file-reverted", { detail: result }));
    return result;
  }

  async function revert() {
    if (!sessionId || !current || current.metadata.reverted === true || reverting) return;
    const path = String(current.metadata.path ?? current.title);
    const removesFile = current.metadata.before_exists === false;
    // One verb throughout. The button said "Revert file" and its confirmation
    // "Restore file", which read as two different actions.
    if (
      !(await confirm({
        title: removesFile
          ? `Revert ${path}? This change created it, so reverting removes it.`
          : `Revert ${path} to how it was before this change?`,
        body: "Later changes to this file will cause a safe conflict instead of being overwritten.",
        confirmLabel: removesFile ? "Revert and remove" : "Revert file",
        tone: "danger",
      }))
    ) {
      return;
    }
    setStatus("Reverting checkpoint…");
    setReverting(true);
    try {
      const result = await revertOne(current);
      setStatus(result.deleted ? `Reverted: removed ${result.path}.` : `Reverted ${result.path}.`);
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setReverting(false);
    }
  }

  /**
   * Roll the whole turn back on the server from its snapshot: edits, files it
   * created or deleted, and what its commands changed, in one step (5.8).
   */
  async function rollbackTurn(turn: Turn) {
    if (!sessionId || !turn.runId || reverting) return;
    let preview: Awaited<ReturnType<typeof backend.previewRollback>>;
    // Held while it loads: a second click would otherwise open a second dialog.
    setReverting(true);
    setStatus("Checking what a rollback would change…");
    try {
      preview = await backend.previewRollback(sessionId, turn.runId);
      setStatus("");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
      return;
    } finally {
      setReverting(false);
    }
    if (preview.restore.length === 0 && preview.remove.length === 0) {
      setStatus("Nothing to roll back: the workspace already matches how it was before this turn.");
      return;
    }
    if (
      !(await confirm({
        title: "Roll this turn back?",
        body: rollbackSummary(preview),
        confirmLabel: "Roll back turn",
        tone: "danger",
      }))
    ) {
      return;
    }
    setStatus("Rolling the turn back…");
    setReverting(true);
    try {
      const result = await backend.rollbackTurn(sessionId, turn.runId);
      useSession.setState((state) => ({
        artifacts: state.artifacts.map((item) =>
          item.run_id === turn.runId && item.kind === "file_checkpoint"
            ? { ...item, metadata: { ...item.metadata, reverted: true } }
            : item.id === `turn-${turn.runId}`
              ? { ...item, metadata: { ...item.metadata, rolled_back_at: Date.now() / 1000 } }
              : item,
        ),
      }));
      window.dispatchEvent(new CustomEvent("flow:file-reverted", { detail: result }));
      const skipped = result.skipped?.length ?? 0;
      setStatus(
        `Rolled back: ${result.restored} file${result.restored === 1 ? "" : "s"} restored` +
          (result.removed.length ? `, ${result.removed.length} removed` : "") +
          // B-066: a path behind a link, or a file another program holds open,
          // is left as it is rather than acted on through the link.
          (skipped
            ? `, ${skipped} left unchanged (behind a link, or open in another program)`
            : "") +
          ".",
      );
    } catch (error) {
      setStatus(error instanceof Error ? error.message : String(error));
    } finally {
      setReverting(false);
    }
  }

  async function revertTurn(turn: Turn) {
    if (!sessionId || reverting) return;
    if (turn.runId && snapshotRuns.has(turn.runId)) {
      await rollbackTurn(turn);
      return;
    }
    const pending = turn.items.filter((item) => item.metadata.reverted !== true);
    if (pending.length === 0) return;
    if (
      !(await confirm({
        title: `Revert all ${pending.length} file${pending.length === 1 ? "" : "s"} from this turn?`,
        body: "Each file is restored to what it was before the turn began. A file changed since then will stop the revert with a conflict rather than being overwritten.",
        confirmLabel: "Revert turn",
        tone: "danger",
      }))
    ) {
      return;
    }
    setStatus("Reverting this turn…");
    setReverting(true);
    // Newest first. When a turn edited the same file twice, each checkpoint's
    // preimage is the state the *previous* one left, so restoring the oldest
    // first would fail the integrity check on the newer one -- the backend
    // answers that with a `checkpoint_conflict` rather than overwriting.
    const ordered = [...pending].sort((a, b) => b.created_at - a.created_at);
    let done = 0;
    try {
      for (const checkpoint of ordered) {
        await revertOne(checkpoint);
        done += 1;
      }
      setStatus(`Reverted ${done} file${done === 1 ? "" : "s"} from this turn.`);
    } catch (error) {
      const reason = error instanceof Error ? error.message : String(error);
      // Say exactly how far it got. "Failed" alone would leave the user unsure
      // whether the workspace is original, fully reverted, or somewhere between.
      setStatus(
        done === 0
          ? `Nothing was reverted: ${reason}`
          : `Reverted ${done} of ${ordered.length} files, then stopped: ${reason}`,
      );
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
        {turns.map((turn, index) => {
          const pending = turn.items.filter((item) => item.metadata.reverted !== true);
          return (
            // Two visits to one run are separate groups, so the run id alone
            // is not unique; the group's newest checkpoint is.
            <div
              key={`${turn.runId ?? "unattributed"}:${turn.items[0].id}`}
              className="checkpoint-turn"
            >
              <div className="checkpoint-turn-header">
                <span>
                  Turn {turns.length - index} · {turn.items.length} file
                  {turn.items.length === 1 ? "" : "s"}
                </span>
                {(pending.length > 1 || (turn.runId && snapshotRuns.has(turn.runId))) && (
                  <button
                    type="button"
                    className="checkpoint-turn-revert"
                    disabled={!sessionId || reverting}
                    onClick={() => void revertTurn(turn)}
                    title={
                      turn.runId && snapshotRuns.has(turn.runId)
                        ? "Undo everything this turn changed, including what its commands did"
                        : "Revert each file this turn edited"
                    }
                  >
                    <Undo2 aria-hidden size={12} />
                    {turn.runId && snapshotRuns.has(turn.runId) ? "Roll back turn" : "Revert turn"}
                  </button>
                )}
              </div>
              {turn.items.map((item) => (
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
            </div>
          );
        })}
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
