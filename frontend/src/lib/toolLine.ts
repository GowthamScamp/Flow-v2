import type { ToolCard } from "../store/session";

/** How a tool reads in a one-line row. Others keep their own name. */
const VERBS: Record<string, string> = {
  command_status: "Check",
  edit_file: "Edit",
  git: "Git",
  glob: "Find",
  graph_query: "Graph",
  grep: "Search",
  list_dir: "List",
  plan: "Plan",
  read_file: "Read",
  run_command: "Run",
  run_tests: "Test",
  write_file: "Write",
};

export function toolVerb(name: string): string {
  return VERBS[name] ?? name;
}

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
  const added = lineCount(card.args.new_string);
  const start = card.args.start_line;
  const end = card.args.end_line;
  const removed =
    typeof start === "number" && typeof end === "number"
      ? end - start + 1
      : lineCount(card.args.old_string);
  return `+${added} −${removed}`;
}
