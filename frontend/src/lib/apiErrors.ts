/** Whether the server answered that what was asked for does not exist (404). */
export function isNotFound(error: unknown): boolean {
  return error instanceof Error && (error as Error & { status?: unknown }).status === 404;
}
