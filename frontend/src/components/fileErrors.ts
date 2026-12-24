/** Why a workspace file cannot be shown, in words that say what to do about it. */
export function fileErrorText(cause: unknown, path = "This file"): string {
  const status =
    cause instanceof Error ? (cause as Error & { status?: unknown }).status : undefined;
  if (status === 413) return `${path} is over 2 MB, which is too large to open here.`;
  if (status === 415) return `${path} is not text (UTF-8), so it cannot be shown here.`;
  if (status === 404) return `${path} is no longer in the workspace.`;
  return cause instanceof Error ? cause.message : String(cause);
}
