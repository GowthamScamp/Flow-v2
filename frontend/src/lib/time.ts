/**
 * One place for dates and counts shown to people.
 *
 * Timestamps from the backend are epoch seconds. Relative labels use the
 * browser's locale through `Intl.RelativeTimeFormat`; the absolute form uses the
 * local time zone and is what a tooltip should show next to a relative label.
 */

const UNITS: readonly [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 31_536_000],
  ["month", 2_592_000],
  ["week", 604_800],
  ["day", 86_400],
  ["hour", 3_600],
  ["minute", 60],
];

let relativeFormatter: Intl.RelativeTimeFormat | null = null;
let absoluteFormatter: Intl.DateTimeFormat | null = null;

function relative(): Intl.RelativeTimeFormat {
  relativeFormatter ??= new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
  return relativeFormatter;
}

function absolute(): Intl.DateTimeFormat {
  absoluteFormatter ??= new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return absoluteFormatter;
}

/** "just now", "5 minutes ago", "yesterday", "in 2 hours" — from epoch seconds. */
export function formatRelative(epochSeconds: number, nowMs: number = Date.now()): string {
  if (!Number.isFinite(epochSeconds)) return "";
  const delta = epochSeconds - nowMs / 1_000;
  const magnitude = Math.abs(delta);
  if (magnitude < 45) return "just now";
  for (const [unit, size] of UNITS) {
    if (magnitude >= size || unit === "minute") {
      return relative().format(Math.round(delta / size), unit);
    }
  }
  return "just now";
}

/** Local date and time, e.g. "Oct 6, 2026, 7:42 PM". */
export function formatAbsolute(epochSeconds: number): string {
  if (!Number.isFinite(epochSeconds)) return "";
  return absolute().format(new Date(epochSeconds * 1_000));
}

/** "1 message", "3 messages", "1,204 messages". */
export function plural(count: number, singular: string, pluralForm = `${singular}s`): string {
  return `${count.toLocaleString()} ${count === 1 ? singular : pluralForm}`;
}
