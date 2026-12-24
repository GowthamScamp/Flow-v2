import { useEffect, useRef, useState } from "react";
import "@xterm/xterm/css/xterm.css";
import { isRunning, useShells } from "../store/shells";
import { attachShell, endShell } from "./shellSessions";

/**
 * Your own shell in the workspace folder, on a real terminal (5.10). Loaded only
 * when opened. This draws a shell; `shellSessions` keeps it, so leaving this tab
 * and coming back finds the same shell with its output and whatever it runs.
 */
export default function TerminalView({ workspaceId }: { workspaceId: string }) {
  const host = useRef<HTMLDivElement>(null);
  const shell = useShells((state) => state.shells[workspaceId]);
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    if (!host.current) return;
    return attachShell(workspaceId, host.current);
  }, [workspaceId, generation]);

  return (
    <div className="terminal-view">
      {shell && !isRunning(shell) && (
        <div className="terminal-status" role="status">
          <span>{shell.message || "The terminal closed."}</span>
          <button
            className="secondary-action"
            onClick={() => {
              endShell(workspaceId);
              setGeneration((value) => value + 1);
            }}
          >
            Start a new shell
          </button>
        </div>
      )}
      {shell?.state === "connecting" && (
        <p className="terminal-status" role="status">
          Starting a shell…
        </p>
      )}
      <div className="terminal-host" ref={host} role="group" aria-label="Terminal" />
    </div>
  );
}
