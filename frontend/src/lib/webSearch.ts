import type { MenuChoice } from "../components/ui/MenuButton";

/**
 * Web search, one choice for Work, Research and Code (ADR-057, the owner's
 * review of 2026-11-08). It is a setting, and it also rides on every prompt,
 * so a change applies to the next message without reopening the conversation.
 */
export type WebSearchMode = "off" | "ask" | "auto";

const MODES: readonly WebSearchMode[] = ["off", "ask", "auto"];

export function isWebSearchMode(value: unknown): value is WebSearchMode {
  return MODES.includes(value as WebSearchMode);
}

/** The stored choice, or Ask each time when there is none yet. */
export function webSearchMode(value: unknown): WebSearchMode {
  return isWebSearchMode(value) ? value : "ask";
}

/** The menu's choices. Research asks once per round of searches, not per query. */
export function webSearchChoices(
  mode: "work" | "research" | "coding",
): readonly MenuChoice<WebSearchMode>[] {
  return [
    {
      value: "off",
      label: "Off",
      hint:
        mode === "research"
          ? "Uses only your files and documents."
          : "Answers without searching the web.",
    },
    {
      value: "ask",
      label: "Ask",
      hint:
        mode === "research"
          ? "Shows each round of searches and asks first."
          : "Asks before each search or page it reads.",
    },
    {
      value: "auto",
      label: "Auto",
      hint: "Searches the web when it helps, without asking.",
    },
  ];
}
