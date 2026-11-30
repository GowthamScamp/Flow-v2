import { FileText } from "lucide-react";
import { useApp } from "../../store/app";
import { effectiveChoice, FORMATS, isMode, useResearchRun } from "../../store/researchRun";
import { MenuButton } from "../ui/MenuButton";

/** The next research run's output format, in the composer's toolbar. How
 * deep it goes is the Research chip beside it (Off, Standard, Deep). */
export function ResearchOptions() {
  const mode = useResearchRun((state) => state.mode);
  const format = useResearchRun((state) => state.format);
  const setFormat = useResearchRun((state) => state.setFormat);
  // Read here, not only in the store, so a change in Settings redraws the menu.
  const defaultMode = useApp((state) => state.bootstrap?.settings.research.default_preset);
  const chosen = effectiveChoice({ mode, format }, isMode(defaultMode) ? defaultMode : "standard");

  return (
    <div className="research-options" role="group" aria-label="Research options">
      <MenuButton
        label="Format"
        value={chosen.format}
        choices={FORMATS}
        onChange={setFormat}
        icon={<FileText aria-hidden size={14} />}
      />
    </div>
  );
}
