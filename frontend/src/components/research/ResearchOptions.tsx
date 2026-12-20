import { FileText } from "lucide-react";
import { useApp } from "../../store/app";
import {
  effectiveChoice,
  FORMATS,
  isMode,
  useResearchRun,
  type ResearchFormat,
} from "../../store/researchRun";
import { useSession } from "../../store/session";
import { MenuButton } from "../ui/MenuButton";

/** The next research run's format (Answer or Report) and how to change it. */
export function useResearchFormat(): {
  visible: boolean;
  value: ResearchFormat;
  choices: typeof FORMATS;
  choose: (next: ResearchFormat) => void;
} {
  const sessionMode = useSession((state) => state.mode);
  const mode = useResearchRun((state) => state.mode);
  const format = useResearchRun((state) => state.format);
  const setFormat = useResearchRun((state) => state.setFormat);
  // Read here, not only in the store, so a change in Settings redraws the menu.
  const defaultMode = useApp((state) => state.bootstrap?.settings.research.default_preset);
  const chosen = effectiveChoice({ mode, format }, isMode(defaultMode) ? defaultMode : "standard");
  return {
    visible: sessionMode === "research",
    value: chosen.format,
    choices: FORMATS,
    choose: setFormat,
  };
}

/** The next research run's output format, a chip beside ＋ on a research
 * task. How deep it goes is the Research chip beside it (Off, Standard, Deep). */
export function ResearchOptions() {
  const { value, choices, choose } = useResearchFormat();

  return (
    <div className="research-options" role="group" aria-label="Research options">
      <MenuButton
        label="Format"
        value={value}
        choices={choices}
        onChange={choose}
        icon={<FileText aria-hidden size={14} />}
      />
    </div>
  );
}
