import type { ToolCard } from "../store/session";

/**
 * How a tool reads in a one-line row: a verb, with its target beside it. Every
 * tool the backend registers is here; one it adds later still reads as words.
 */
export const TOOL_VERBS: Readonly<Record<string, string>> = {
  browser_act: "Use the page",
  browser_look: "Look at the page",
  browser_open: "Open page",
  code_graph: "Code graph",
  command_status: "Check command",
  computer_act: "Use the app",
  computer_apps: "List open apps",
  computer_look: "Look at the app",
  edit_file: "Edit",
  fetch_page: "Read page",
  find_tools: "Find app tools",
  git: "Git",
  glob: "Find files",
  graph_query: "Code graph",
  grep: "Search files",
  list_dir: "List",
  office_edit: "Edit",
  office_read: "Read",
  office_write: "Write",
  plan: "Plan",
  read_file: "Read",
  read_skill_file: "Read skill file",
  read_source: "Read source",
  recall_memory: "Recall",
  run_command: "Run",
  run_tests: "Test",
  save_note: "Save note",
  search_code: "Search files",
  search_documents: "Search documents",
  search_papers: "Search papers",
  search_wikipedia: "Search Wikipedia",
  synthesize: "Write report",
  use_skill: "Use skill",
  use_tool: "Use app",
  web_search: "Search the web",
  write_file: "Write",
};

/** "some_tool" as "Some tool". */
function words(name: string): string {
  const text = name.replace(/[_-]+/g, " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : name;
}

export function toolVerb(name: string): string {
  return TOOL_VERBS[name] ?? words(name);
}

/** A card's state, in a word. */
export const TOOL_STATE_LABEL: Record<ToolCard["status"], string> = {
  running: "Running",
  ok: "Done",
  error: "Failed",
};

const MAX_TARGET = 72;

function short(value: string): string {
  const clean = value.replace(/\s+/g, " ").trim();
  return clean.length > MAX_TARGET ? `${clean.slice(0, MAX_TARGET - 1)}…` : clean;
}

function field(args: Record<string, unknown>, ...names: string[]): string {
  for (const name of names) {
    const value = args[name];
    if (typeof value === "string" && value.trim()) return value;
  }
  return "";
}

/** The arguments that say what a call was about, for tools not named below. */
const TARGETS = ["path", "file_path", "command", "query", "pattern", "url", "name", "action"];

/**
 * What a call was about: which file, which command, which query. The value,
 * never the argument's name, which the verb already implies. Empty when the
 * verb says it all (a report's whole draft is not a target).
 */
export function toolTarget(name: string, args: Record<string, unknown>): string {
  switch (name) {
    // A window's id means nothing outside the agent; its result names the app.
    case "computer_look":
    case "computer_apps":
    case "synthesize":
      return "";
    case "computer_act":
    case "browser_act":
      // The action, never what was typed: it may be private.
      return field(args, "action").replaceAll("_", " ");
    case "browser_look":
      return short(field(args, "find"));
    case "save_note":
      return short(field(args, "source"));
    case "grep":
    case "glob":
    case "search_code":
      return short(field(args, "pattern", "query"));
    case "use_tool": {
      // "github__create_issue" is the app, then its tool.
      const [app, ...rest] = field(args, "name").split("__");
      return short(rest.length ? `${app} · ${rest.join(" ").replaceAll("_", " ")}` : app);
    }
    case "graph_query":
    case "code_graph":
      return short(
        [field(args, "action").replaceAll("_", " "), field(args, "name")].filter(Boolean).join(" "),
      );
    case "git":
      return short([field(args, "action"), field(args, "path")].filter(Boolean).join(" "));
    case "plan":
      if (Array.isArray(args.steps)) {
        return `${args.steps.length} step${args.steps.length === 1 ? "" : "s"}`;
      }
      break;
  }
  const value =
    field(args, ...TARGETS) ||
    Object.values(args).find((item): item is string => typeof item === "string" && item !== "");
  if (value) return short(value);
  const count = Object.keys(args).length;
  return count ? `${count} argument${count === 1 ? "" : "s"}` : "";
}

/** How edit_file (backend/app/tools/code/edit_file.py) says so in its result. */
const USERS_VERSION = "The user changed this edit before approving it.";

function lineCount(value: unknown): number {
  if (typeof value !== "string" || value === "") return 0;
  return value.replace(/\n$/, "").split("\n").length;
}

/** "+3 −1" for an edit that landed, from what it replaced; null when there is nothing to say. */
export function toolChange(card: ToolCard): string | null {
  if (card.status !== "ok") return null;
  if (card.name === "write_file") {
    const added = lineCount(card.args.content);
    return added ? `+${added}` : null;
  }
  if (card.name !== "edit_file") return null;
  // The user kept part of it, or wrote something else: the arguments say what was
  // asked for, and the step's result says what landed.
  if (card.result?.includes(USERS_VERSION)) return null;
  if (Array.isArray(card.args.edits)) {
    let added = 0;
    let removed = 0;
    for (const edit of card.args.edits as readonly unknown[]) {
      if (typeof edit !== "object" || edit === null) continue;
      const { old_string, new_string } = edit as Record<string, unknown>;
      added += lineCount(new_string);
      removed += lineCount(old_string);
    }
    return `+${added} −${removed}`;
  }
  const added = lineCount(card.args.new_string);
  const start = card.args.start_line;
  const end = card.args.end_line;
  const removed =
    typeof start === "number" && typeof end === "number"
      ? end - start + 1
      : lineCount(card.args.old_string);
  return `+${added} −${removed}`;
}
