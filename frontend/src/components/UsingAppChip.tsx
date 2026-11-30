import { Square } from "lucide-react";
import { useSession } from "../store/session";

/**
 * "Using Notepad ■" in the top bar while Flow's hands are on an app, so the
 * screen never changes without the window saying who is doing it. ■ stops
 * the run, the same as the composer's Stop.
 */
export function UsingAppChip() {
  const app = useSession((state) => state.usingApp);
  const stop = useSession((state) => state.stop);
  const stopping = useSession((state) => state.stopping);
  if (!app) return null;
  return (
    <span className="using-app-chip">
      <span className="using-app-dot" aria-hidden />
      <span role="status">Using {app}</span>
      <button
        type="button"
        onClick={stop}
        disabled={stopping}
        aria-label={stopping ? "Stopping…" : `Stop using ${app}`}
        title="Stop the run"
      >
        <Square aria-hidden size={10} fill="currentColor" />
      </button>
    </span>
  );
}
