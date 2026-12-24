/**
 * Keeping an open Settings window and the saved settings in step.
 *
 * Settings are saved whole, so an edit made from an old copy would undo
 * whatever changed since: an "Always allow" given in a session, a folder
 * selected elsewhere, a second edit made while the first was saving. `rebase`
 * replays one side's changes onto the other, field by field, so only what was
 * edited is ever overwritten.
 */

type Fields = Record<string, unknown>;

function isFields(value: unknown): value is Fields {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Whether two values would be stored alike. The server trims text, so "Be
 * brief. " and "Be brief." are the same setting: without this, a pause while
 * typing took the space back out of the box.
 */
export function sameSettings(a: unknown, b: unknown): boolean {
  return comparable(a) === comparable(b);
}

function comparable(value: unknown): string {
  return (
    JSON.stringify(value, (_key, item: unknown) =>
      typeof item === "string" ? item.trim() : item,
    ) ?? ""
  );
}

function merge(base: unknown, edited: unknown, current: unknown): unknown {
  if (!isFields(edited) || !isFields(current)) {
    // Alike already: keep the edited copy, with the spaces still being typed.
    if (sameSettings(edited, current)) return edited;
    return sameSettings(edited, base) ? current : edited;
  }
  const before = isFields(base) ? base : {};
  const result: Fields = {};
  for (const key of new Set([...Object.keys(current), ...Object.keys(edited)])) {
    if (key in edited && key in current) {
      result[key] = merge(before[key], edited[key], current[key]);
    } else if (key in edited) {
      // Gone from the current copy. Added or changed here: keep it.
      if (!(key in before) || !sameSettings(edited[key], before[key])) result[key] = edited[key];
    } else if (!(key in before)) {
      // Added to the current copy since. (Known before and missing from the
      // edited one means it was removed here, so it stays out.)
      result[key] = current[key];
    }
  }
  return result;
}

/** `current`, with what changed between `base` and `edited` applied to it. */
export function rebase<T extends object>(base: T, edited: T, current: T): T {
  return merge(base, edited, current) as T;
}
