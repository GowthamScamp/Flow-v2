import { FileText, Gauge } from "lucide-react";
import { useApp } from "../../store/app";
import { effectiveChoice, FORMATS, isMode, MODES, useResearchRun } from "../../store/researchRun";
import { MenuButton } from "../ui/MenuButton";

/** The next research run's mode and output format, as two menus in the
 * composer's toolbar. Each choice says what it does. */
export function ResearchOptions() {
  const mode = useResearchRun((state) => state.mode);
  const format = useResearchRun((state) => state.format);
  const setMode = useResearchRun((state) => state.setMode);
  const setFormat = useResearchRun((state) => state.setFormat);
  // Read here, not only in the store, so a change in Settings redraws the menu.
  const defaultMode = useApp((state) => state.bootstrap?.settings.research.default_preset);
  const chosen = effectiveChoice({ mode, format }, isMode(defaultMode) ? defaultMode : "standard");

  return (
    <div className="research-options" role="group" aria-label="Research options">
      <MenuButton
        label="Mode"
        value={chosen.mode}
        choices={MODES}
        onChange={setMode}
        icon={<Gauge aria-hidden size={14} />}
      />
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
