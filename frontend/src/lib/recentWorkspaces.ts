/**
 * Most recently used workspaces, newest first (5.1). A convenience kept in
 * this window's storage: losing it only changes the order of a list.
 */

const KEY = "friday:recent-workspaces";
const MAX = 12;

function read(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(value) ? value.filter((item) => typeof item === "string") : [];
  } catch {
    return [];
  }
}

export function rememberWorkspace(id: string): void {
  const next = [id, ...read().filter((item) => item !== id)].slice(0, MAX);
  try {
    localStorage.setItem(KEY, JSON.stringify(next));
  } catch {
    // Storage unavailable: the picker falls back to its default order.
  }
}

/** ``items`` ordered most recently used first; unused ones keep their order. */
export function byRecentUse<T extends { id: string }>(items: readonly T[]): T[] {
  const order = read();
  const rank = (id: string) => {
    const index = order.indexOf(id);
    return index < 0 ? order.length : index;
  };
  return [...items]
    .map((item, index) => ({ item, index }))
    .sort((a, b) => rank(a.item.id) - rank(b.item.id) || a.index - b.index)
    .map(({ item }) => item);
}
