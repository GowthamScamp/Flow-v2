import { create } from "zustand";
import type { ThinkingCard, TimelineItem, ToolCard } from "./session";

/**
 * A reply's way to its answer -- thinking, searching, reading -- shown as one
 * block instead of a row per step (the owner's review, 2026-10-30). Grouping is
 * derived from the timeline, so a reopened conversation groups the same way.
 *
 * Only reads are steps. An edit, a command or anything that asks for approval
 * keeps a card of its own: those are what the user needs to see and decide on.
 */
const STEP_TOOLS = new Set([
  "web_search",
  "fetch_page",
  "read_source",
  "search_papers",
  "search_wikipedia",
  "search_documents",
  "recall_memory",
  "read_file",
  "list_dir",
  "glob",
  "grep",
  "graph_query",
  "code_graph",
  "search_code",
]);

export type ActivityStep = ThinkingCard | ToolCard;

/** Row keys of a group of steps start with this, then the first step's id. */
export const ACTIVITY_PREFIX = "activity:";

export function isActivityStep(item: TimelineItem): item is ActivityStep {
  return item.kind === "thinking" || (item.kind === "tool" && STEP_TOOLS.has(item.name));
}

/**
 * The transcript's rows, as keys: an item's own id, or `activity:<first id>`
 * for a run of consecutive steps. Strings, so a shallow comparison tells the
 * list when the rows changed; a group keeps its key as steps join it.
 */
export function transcriptRowKeys(timeline: TimelineItem[]): string[] {
  const keys: string[] = [];
  let grouping = false;
  for (const item of timeline) {
    if (isActivityStep(item)) {
      if (!grouping) keys.push(`${ACTIVITY_PREFIX}${item.id}`);
      grouping = true;
    } else {
      keys.push(item.id);
      grouping = false;
    }
  }
  return keys;
}

/** The steps of the group that starts with `firstId`. */
export function activitySteps(timeline: TimelineItem[], firstId: string): ActivityStep[] {
  const start = timeline.findIndex((item) => item.id === firstId);
  if (start < 0) return [];
  const steps: ActivityStep[] = [];
  for (let index = start; index < timeline.length; index += 1) {
    const item = timeline[index];
    if (!isActivityStep(item)) break;
    steps.push(item);
  }
  return steps;
}

interface ActivityToggleState {
  /** Bumped by the shortcut; every block takes `open` when it changes. */
  generation: number;
  open: boolean;
  toggleAll: () => void;
}

/** Whether any activity block on screen is open, or null when there is none. */
function anyBlockOpen(): boolean | null {
  if (typeof document === "undefined") return null;
  const heads = document.querySelectorAll(".activity-head[aria-expanded]");
  if (heads.length === 0) return null;
  return Array.from(heads).some((head) => head.getAttribute("aria-expanded") === "true");
}

/** One switch (Mod+Shift+E) for every activity block in the conversation: it
 * collapses them all when any is open, and opens them all when none is. It
 * used to alternate from "open", so with every block already folded -- as
 * they are once a reply is written -- the first press did nothing (B-189). */
export const useActivityToggle = create<ActivityToggleState>((set) => ({
  generation: 0,
  open: true,
  toggleAll: () =>
    set((state) => {
      const anyOpen = anyBlockOpen();
      return {
        generation: state.generation + 1,
        open: anyOpen === null ? !state.open : !anyOpen,
      };
    }),
}));
