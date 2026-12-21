/**
 * A task with no title yet, named in the app's words.
 *
 * The server answers "(untitled)", and every list, search result, the top bar
 * and the Task Center printed it as it came, brackets and all. The API client
 * names it where it arrives (api/client.ts), which says it once for all of
 * them. Kept apart from the client so a test that stubs the client keeps it.
 */
const SERVER_UNTITLED = "(untitled)";
const UNTITLED_TASK = "Untitled task";
const UNTITLED_SESSION = "Untitled session";

export function readableTitle<T extends { title: string; mode: string }>(item: T): T {
  if (item.title.trim() && item.title !== SERVER_UNTITLED) return item;
  return { ...item, title: item.mode === "coding" ? UNTITLED_SESSION : UNTITLED_TASK };
}

/** True for a title the app made up, so renaming starts from an empty field. */
export function isPlaceholderTitle(title: string): boolean {
  return title === UNTITLED_TASK || title === UNTITLED_SESSION || title === SERVER_UNTITLED;
}
