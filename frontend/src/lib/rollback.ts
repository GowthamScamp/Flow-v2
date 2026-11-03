function fileCount(count: number): string {
  return `${count} file${count === 1 ? "" : "s"}`;
}

/** What a rollback will do, led by what the user stands to lose. */
export function rollbackSummary(preview: {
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
