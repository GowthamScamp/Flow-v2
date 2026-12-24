import type { ActivityStep } from "../store/activity";
import type { ToolCard } from "../store/session";
import { toolVerb } from "../lib/toolLine";

/** What a block says about its steps, in words. Pure, so it is tested alone. */

export interface SearchHit {
  title: string;
  url: string;
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "") || url;
  } catch {
    return url;
  }
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function quoted(value: string, limit = 60): string {
  const clean = value.replace(/\s+/g, " ").trim();
  return `“${clean.length > limit ? `${clean.slice(0, limit - 1)}…` : clean}”`;
}

/**
 * The results of a search, from the tool's own output: numbered lines with the
 * address under each title (tools/research/scholarly.py ranked_search_lines).
 * Read from the text the transcript already keeps, so a reopened conversation
 * shows them too.
 */
export function searchHits(result: string | undefined): SearchHit[] {
  if (!result || result.startsWith("ERROR:")) return [];
  const hits: SearchHit[] = [];
  const pattern = /^\d+\.\s+(.+)\n\s+(https?:\/\/\S+)/gm;
  for (const match of result.matchAll(pattern)) {
    hits.push({ title: match[1].trim(), url: match[2].trim() });
  }
  return hits;
}

/** The title a fetched page reported, from fetch_page's "# title" line. */
export function pageTitle(result: string | undefined): string | null {
  const match = result?.match(/^# (.+)$/m);
  return match ? match[1].trim() : null;
}

/** Whether a call answered with something other than its data: skipped, out
 * of time, or the page budget reached. Those read as notes, not failures. */
export function isNotice(step: ToolCard): boolean {
  const result = step.result ?? "";
  return (
    step.status === "ok" &&
    (result.startsWith("Skipped ") ||
      result.startsWith("Search time (") ||
      result.startsWith("You have read ") ||
      result.startsWith("You already searched"))
  );
}

const SEARCHES = new Set([
  "web_search",
  "search_papers",
  "search_wikipedia",
  "search_documents",
  "recall_memory",
]);
const PAGES = new Set(["fetch_page", "read_source"]);
const FILE_SEARCHES = new Set([
  "grep",
  "glob",
  "list_dir",
  "search_code",
  "graph_query",
  "code_graph",
]);

/** The file a read names. The tool's own argument is `file_path`; 2.x used `path`. */
function fileOf(args: Record<string, unknown>): string {
  return text(args.file_path) || text(args.path);
}

/** What a question to the code graph is about: "callers of parse_config". */
function graphTopic(args: Record<string, unknown>): string {
  const action = text(args.action).replaceAll("_", " ");
  const name = text(args.name);
  return name ? `${action || "about"} ${quoted(name)}` : action;
}

/** The step underway, as the header says it while the block is live. */
export function liveLabel(step: ActivityStep | undefined): string {
  if (!step || step.kind === "thinking") return "Thinking…";
  const args = step.args;
  switch (step.name) {
    case "web_search":
      return `Searching ${quoted(text(args.query))}…`;
    case "search_papers":
      return `Searching papers for ${quoted(text(args.query))}…`;
    case "search_wikipedia":
      return `Searching Wikipedia for ${quoted(text(args.query))}…`;
    case "search_documents":
      return "Searching your documents…";
    case "recall_memory":
      return "Searching earlier tasks and sessions…";
    case "fetch_page":
    case "read_source":
      return `Reading ${hostOf(text(args.url) || text(args.source))}…`;
    case "read_file":
      return `Reading ${fileOf(args) || "a file"}…`;
    case "list_dir":
      return `Listing ${text(args.path) || "a folder"}…`;
    case "grep":
    case "glob":
    case "search_code":
      return `Searching files for ${quoted(text(args.pattern) || text(args.query))}…`;
    case "graph_query":
    case "code_graph":
      return `Checking the code graph${graphTopic(args) ? `: ${graphTopic(args)}` : ""}…`;
    default:
      return `${toolVerb(step.name)}…`;
  }
}

/** One step as it reads in the expanded list, once done. */
export function stepTitle(step: ToolCard): string {
  const args = step.args;
  switch (step.name) {
    case "web_search":
      return `Searched ${quoted(text(args.query))}`;
    case "search_papers":
      return `Searched papers for ${quoted(text(args.query))}`;
    case "search_wikipedia":
      return `Searched Wikipedia for ${quoted(text(args.query))}`;
    case "search_documents":
      return `Searched your documents for ${quoted(text(args.query))}`;
    case "recall_memory":
      return `Searched earlier tasks and sessions for ${quoted(text(args.query))}`;
    case "fetch_page":
    case "read_source": {
      const url = text(args.url) || text(args.source);
      return pageTitle(step.result) ?? hostOf(url);
    }
    case "read_file":
      return `Read ${fileOf(args) || "a file"}`;
    case "list_dir":
      return `Listed ${text(args.path) || "a folder"}`;
    case "grep":
    case "glob":
    case "search_code":
      return `Searched files for ${quoted(text(args.pattern) || text(args.query))}`;
    case "graph_query":
    case "code_graph":
      return `Checked the code graph${graphTopic(args) ? `: ${graphTopic(args)}` : ""}`;
    default:
      return toolVerb(step.name);
  }
}

function plural(count: number, one: string, many = `${one}s`): string {
  return `${count} ${count === 1 ? one : many}`;
}

/** How long the steps took, when it is known: a reopened conversation keeps
 * the steps but not their timing. */
export function thoughtMs(steps: ActivityStep[]): number {
  return steps.reduce((total, step) => {
    if (step.kind !== "thinking" || !step.startedAt || !step.endedAt) return total;
    return total + Math.max(0, step.endedAt - step.startedAt);
  }, 0);
}

export function seconds(ms: number): string {
  return ms < 60_000
    ? `${Math.max(1, Math.round(ms / 1000))}s`
    : `${Math.floor(ms / 60_000)}m ${Math.round((ms % 60_000) / 1000)}s`;
}

/**
 * The finished block's one line: "Thought for 6s · 2 searches · read 4 pages".
 * `inCode` names searches of the project's files for what they are there; a
 * Work task looks through files that are rarely code.
 */
export function activitySummary(steps: ActivityStep[], inCode = true): string {
  const tools = steps.filter((step): step is ToolCard => step.kind === "tool");
  const parts: string[] = [];
  if (steps.some((step) => step.kind === "thinking")) {
    const ms = thoughtMs(steps);
    parts.push(ms >= 1000 ? `thought for ${seconds(ms)}` : "thought");
  }
  const searches = tools.filter((step) => SEARCHES.has(step.name) && !isNotice(step));
  if (searches.length) parts.push(plural(searches.length, "search", "searches"));
  const pages = tools.filter(
    (step) => PAGES.has(step.name) && step.status === "ok" && !isNotice(step),
  );
  if (pages.length) parts.push(`read ${plural(pages.length, "page")}`);
  const files = tools.filter((step) => step.name === "read_file" && step.status === "ok");
  if (files.length) parts.push(`read ${plural(files.length, "file")}`);
  const lookups = tools.filter((step) => FILE_SEARCHES.has(step.name));
  if (lookups.length) {
    const what = inCode ? "code" : "file";
    parts.push(plural(lookups.length, `${what} search`, `${what} searches`));
  }
  const failed = tools.filter((step) => step.status === "error");
  if (failed.length) parts.push(`${failed.length} failed`);
  const line = parts.join(" · ") || "worked";
  return line.charAt(0).toUpperCase() + line.slice(1);
}

/** The sites a block read (or, with nothing read, found), first seen first. */
export function siteHosts(steps: ActivityStep[], limit = 4): string[] {
  const read: string[] = [];
  const found: string[] = [];
  for (const step of steps) {
    if (step.kind !== "tool") continue;
    if (PAGES.has(step.name) && step.status === "ok" && !isNotice(step)) {
      read.push(hostOf(text(step.args.url) || text(step.args.source)));
    } else if (step.name === "web_search") {
      found.push(...searchHits(step.result).map((hit) => hostOf(hit.url)));
    }
  }
  const hosts = read.length ? read : found;
  return [...new Set(hosts.filter((host) => host && !host.startsWith("attachment:")))].slice(
    0,
    limit,
  );
}
