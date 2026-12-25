import type { ArtifactRecord } from "../api/types";

export interface RollbackPlan {
  restore: string[];
  remove: string[];
  changed_since: string[];
  /** The snapshot that would tell what was changed since is no longer kept. */
  since_unknown?: boolean;
  /** Kept as they are: the snapshot does not hold them. */
  left_out?: string[];
  /** Those of `left_out` kept because what is in them now would be lost. */
  unsaved?: string[];
}

export interface RollbackOutcome {
  restored: number;
  removed: string[];
  /** Left in place: behind a link, or held open by another program. */
  skipped?: string[];
  left_out?: string[];
  unsaved?: string[];
  /** What undoing goes back to now; null when there is nothing (more) to undo. */
  undo_commit?: string | null;
}

const SHOWN = 5;

function fileCount(count: number): string {
  return `${count} file${count === 1 ? "" : "s"}`;
}

function names(paths: string[]): string {
  const more = paths.length - SHOWN;
  return paths.slice(0, SHOWN).join(", ") + (more > 0 ? ` and ${more} more` : "");
}

function kept(plan: { left_out?: string[]; unsaved?: string[] }): string[] {
  const unsaved = plan.unsaved ?? [];
  const others = (plan.left_out ?? []).filter((path) => !unsaved.includes(path));
  return [
    ...(others.length
      ? [`Kept as they are, because the snapshot does not hold them: ${names(others)}.`]
      : []),
    // Too large by now, ignored, or not readable: no undo could bring it back.
    ...(unsaved.length
      ? [`Kept as they are, because what is in them now cannot be saved first: ${names(unsaved)}.`]
      : []),
  ];
}

/** What a rollback, or undoing one, will do: first what the user stands to lose. */
export function rollbackSummary(preview: RollbackPlan, undo = false): string {
  const parts: string[] = [];
  if (preview.changed_since.length > 0) {
    parts.push(
      (undo
        ? "Changed since the roll back, and lost if you undo it: "
        : "Changed since this turn ended, and lost if you roll back: ") +
        `${names(preview.changed_since)}.`,
    );
  }
  if (preview.since_unknown) {
    parts.push(
      "Flow cannot tell what was changed since: the snapshot that would show it is no longer kept.",
    );
  }
  const actions: string[] = [];
  if (preview.restore.length > 0) actions.push(`${fileCount(preview.restore.length)} restored`);
  if (preview.remove.length > 0) actions.push(`${fileCount(preview.remove.length)} removed`);
  parts.push(
    actions.length > 0
      ? `The workspace returns to how it was before the ${undo ? "roll back" : "turn"}: ${actions.join(", ")}.`
      : "No file in the workspace changes.",
  );
  // By name: a count does not show that one of them is the user's own.
  if (preview.remove.length > 0) parts.push(`Removed: ${names(preview.remove)}.`);
  parts.push(...kept(preview), "Files ignored by .gitignore are not touched.");
  return parts.join(" ");
}

/** The same said when there is nothing to do, with what was kept if anything was. */
export function nothingToDo(sentence: string, preview: RollbackPlan): string {
  return [sentence, ...kept(preview)].join(" ");
}

/** What it did, including what it could not put back. */
export function rollbackOutcome(done: string, result: RollbackOutcome, undo = false): string {
  const skipped = result.skipped?.length ?? 0;
  const counts =
    `${done}: ${fileCount(result.restored)} restored` +
    (result.removed.length ? `, ${result.removed.length} removed` : "") +
    // B-066: a path behind a link, or a file another program holds open,
    // is left as it is rather than acted on through the link.
    (skipped ? `, ${skipped} left unchanged (behind a link, or open in another program)` : "");
  return [
    `${counts}.`,
    ...kept(result),
    // An earlier roll back of this turn, or this one for a file that was held open.
    ...(undo && result.undo_commit ? ["There is more to undo: choose Undo roll back again."] : []),
  ].join(" ");
}

/** The session's artifacts once this turn is rolled back. `null`: no file changed, and
 * the turn does not count as rolled back. */
export function withRollback(
  artifacts: ArtifactRecord[],
  runId: string,
  undoCommit: string | null | undefined,
): ArtifactRecord[] {
  if (undoCommit === null) return artifacts;
  return artifacts.map((item) => {
    if (item.id === `turn-${runId}`) {
      const at = Date.now() / 1000;
      return {
        ...item,
        metadata: { ...item.metadata, rolled_back_at: at, undo_commit: undoCommit },
      };
    }
    // One the user had reverted by itself stays reverted when the rollback is undone.
    return item.run_id === runId && item.kind === "file_checkpoint" && !item.metadata.reverted
      ? { ...item, metadata: { ...item.metadata, reverted: true, by_rollback: true } }
      : item;
  });
}

/** The session's artifacts once this turn's latest rollback is undone. It still counts
 * as rolled back while there is more to undo (`undoCommit`). */
export function withoutRollback(
  artifacts: ArtifactRecord[],
  runId: string,
  undoCommit?: string | null,
): ArtifactRecord[] {
  if (undoCommit) return withRollback(artifacts, runId, undoCommit);
  return artifacts.map((item) => {
    const metadata = { ...item.metadata };
    if (item.id === `turn-${runId}`) {
      delete metadata.rolled_back_at;
      delete metadata.undo_commit;
    } else if (item.run_id === runId && metadata.by_rollback) {
      delete metadata.reverted;
      delete metadata.by_rollback;
    } else {
      return item;
    }
    return { ...item, metadata };
  });
}
