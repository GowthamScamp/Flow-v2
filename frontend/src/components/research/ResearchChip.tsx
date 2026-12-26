import { FlaskConical } from "lucide-react";
import { useApp } from "../../store/app";
import { FOCUS_COMPOSER_EVENT } from "../../store/composer";
import { effectiveChoice, isMode, MODES, useResearchRun } from "../../store/researchRun";
import { useSession } from "../../store/session";
import { MenuButton, type MenuChoice } from "../ui/MenuButton";

export type ResearchChoice = "off" | "standard" | "deep";

/**
 * Research in Work's composer row: Off, Standard or Deep (UX.md §4.2).
 * Research is something a Work task does, not a mode, so this is the one
 * place it is turned on. It says how the next message is worked on, in the same
 * task: what was answered before stays as it is.
 */
export function useResearchChoice(): {
  visible: boolean;
  value: ResearchChoice;
  choices: MenuChoice<ResearchChoice>[];
  choose: (next: ResearchChoice) => void;
  /** Why research cannot be turned on or off now, or null. How deep it goes can
   * always be chosen: that is for the next run. */
  locked: string | null;
} {
  const mode = useSession((state) => state.mode);
  const locked = useSession((state) => state.busy || (state.submitting && !state.sessionId));
  const setResearch = useSession((state) => state.setResearch);
  const chosen = useResearchRun((state) => state.mode);
  const format = useResearchRun((state) => state.format);
  const setMode = useResearchRun((state) => state.setMode);
  const defaultMode = useApp((state) => state.bootstrap?.settings.research.default_preset);

  const depth = effectiveChoice(
    { mode: chosen, format },
    isMode(defaultMode) ? defaultMode : "standard",
  ).mode;
  const on = mode === "research";
  const value: ResearchChoice = on ? depth : "off";
  const choices: MenuChoice<ResearchChoice>[] = [
    { value: "off", label: "Off", hint: "Answers your next message without a research run." },
    ...MODES.map((item) => ({ value: item.value, label: item.label, hint: `${item.hint}.` })),
  ];

  function choose(next: ResearchChoice) {
    if (next === value) return;
    if (next !== "off") setMode(next);
    void setResearch(next !== "off");
  }

  return {
    visible: mode === "work" || on,
    value,
    choices,
    choose,
    locked: locked ? `Stop the current run first to turn research ${on ? "off" : "on"}.` : null,
  };
}

/** The Research chip beside ＋, on a task that researches. */
export function ResearchChip() {
  const { visible, value, choices, choose } = useResearchChoice();
  if (!visible) return null;

  return (
    <MenuButton
      label="Research"
      value={value}
      choices={choices}
      onChange={(next) => {
        choose(next);
        // The chip goes with research, and would take the focus with it.
        if (next === "off") window.dispatchEvent(new Event(FOCUS_COMPOSER_EVENT));
      }}
      icon={<FlaskConical aria-hidden size={14} />}
      className={`research-chip ${value === "off" ? "" : "on"}`}
    />
  );
}
