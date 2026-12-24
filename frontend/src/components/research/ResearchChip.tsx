import { FlaskConical } from "lucide-react";
import { requestNewItem } from "../../lib/modeMemory";
import { useApp } from "../../store/app";
import { takeDraftTo, useComposer } from "../../store/composer";
import { effectiveChoice, isMode, MODES, useResearchRun } from "../../store/researchRun";
import { useSession } from "../../store/session";
import { MenuButton, type MenuChoice } from "../ui/MenuButton";

export type ResearchChoice = "off" | "standard" | "deep";

/**
 * Turn research on or off by starting the new task that needs, taking what was
 * typed along: the choice is made while writing the question, and the new
 * task's empty box read as the question being lost. Attached files belong to
 * the task they were uploaded to (attachments.py checks), so they stay, and
 * the new task's box says so.
 */
function startWith(kind: "work" | "research"): void {
  const { context, files } = useComposer.getState();
  takeDraftTo(`draft:${kind}`);
  if (files[context]?.length) {
    useComposer.setState({
      notice: "Your attached files stay with the other task. Attach them again to use them here.",
    });
  }
  requestNewItem(kind);
}

/**
 * Research in Work's composer row: Off, Standard or Deep (UX.md §4.2).
 * Research is something a Work task does, not a mode, so this is the one
 * place it is turned on.
 *
 * The server picks a task's loop when the task is created, so turning
 * research on or off starts a new task in the same project: on an empty
 * draft that is simply this task changing; with a conversation under way the
 * menu says so first.
 */
/** Research's choice (Off, Standard, Deep) and how to change it. */
export function useResearchChoice(): {
  visible: boolean;
  value: ResearchChoice;
  choices: MenuChoice<ResearchChoice>[];
  choose: (next: ResearchChoice) => void;
} {
  const mode = useSession((state) => state.mode);
  const started = useSession((state) => state.sessionId !== null || state.timeline.length > 0);
  const chosen = useResearchRun((state) => state.mode);
  const format = useResearchRun((state) => state.format);
  const setMode = useResearchRun((state) => state.setMode);
  const defaultMode = useApp((state) => state.bootstrap?.settings.research.default_preset);

  const depth = effectiveChoice(
    { mode: chosen, format },
    isMode(defaultMode) ? defaultMode : "standard",
  ).mode;
  const value: ResearchChoice = mode === "research" ? depth : "off";
  const hasFiles = useComposer((state) => Boolean(state.files[state.context]?.length));
  const switching = started
    ? ` Starts a new task. Your text comes along${hasFiles ? "; attached files stay here" : ""}.`
    : "";
  const choices: MenuChoice<ResearchChoice>[] = [
    {
      value: "off",
      label: "Off",
      hint: `Works on the task without a research run.${mode === "research" ? switching : ""}`,
    },
    ...MODES.map((item) => ({
      value: item.value,
      label: item.label,
      hint: `${item.hint}.${mode === "work" ? switching : ""}`,
    })),
  ];

  function choose(next: ResearchChoice) {
    if (next === value) return;
    if (next === "off") {
      startWith("work");
      return;
    }
    setMode(next);
    if (mode === "work") startWith("research");
  }

  return { visible: mode === "work" || mode === "research", value, choices, choose };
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
      onChange={choose}
      icon={<FlaskConical aria-hidden size={14} />}
      className={`research-chip ${value === "off" ? "" : "on"}`}
    />
  );
}
