import { CircleX, LoaderCircle, Square, SquareTerminal, TerminalSquare, X } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { TOOL_STATE_LABEL } from "../lib/toolLine";
import { isProblem, useSession, type TimelineItem, type ToolCard } from "../store/session";
import { isRunning, useShells } from "../store/shells";
import { useConfirm } from "./ConfirmDialog";
import { handleTabKeyDown } from "./tabKeyboard";
import { Skeleton } from "./ui/StateViews";

// xterm.js loads with the first shell, not with the panel.
const TerminalView = lazy(() => import("./TerminalView"));

export function RuntimePanel({
  onClose,
  workspaceId,
}: {
  onClose: () => void;
  /** Offers the user's own shell when the conversation has a workspace. */
  workspaceId?: string;
}) {
  const timeline = useSession((state) => state.timeline);
  const shell = useShells((state) => (workspaceId ? state.shells[workspaceId] : undefined));
  // Reopened with a shell running, the panel opens on it: that is what was
  // left. Unless the agent is running a command: the panel opens by itself to
  // show that (Workbench), so that is what it shows.
  const [chosen, setTab] = useState<"terminal" | "shell" | "problems">(() =>
    isRunning(shell) && !timeline.some(isRunningCommand) ? "shell" : "terminal",
  );
  // Without a folder there is no Shell tab to be on.
  const tab = chosen === "shell" && !workspaceId ? "terminal" : chosen;
  // Which workspace's shell was asked for, not just that one was: another
  // workspace's is its own, and must not start because this one did.
  const [shellAskedIn, setShellAskedIn] = useState<string | null>(null);
  const shellOpen = shell !== undefined || (workspaceId && shellAskedIn === workspaceId);
  const confirm = useConfirm();

  async function endShell() {
    if (!workspaceId) return;
    if (
      !(await confirm({
        title: "End this shell?",
        body: "Anything still running in it stops, and its output is cleared.",
        confirmLabel: "End the shell",
        tone: "danger",
      }))
    ) {
      return;
    }
    setShellAskedIn(null);
    (await import("./shellSessions")).endShell(workspaceId);
  }
  const commandTools = useMemo(
    () =>
      timeline.filter(
        (item): item is ToolCard =>
          item.kind === "tool" && (item.name === "run_command" || item.name === "run_tests"),
      ),
    [timeline],
  );
  const errors = useMemo(() => timeline.filter(isProblem), [timeline]);

  return (
    <section className="runtime-panel" aria-label="Runtime output">
      <header>
        <div role="tablist" aria-label="Runtime views">
          <button
            role="tab"
            id="runtime-tab-terminal"
            aria-controls="runtime-panel-body"
            aria-selected={tab === "terminal"}
            tabIndex={tab === "terminal" ? 0 : -1}
            className={tab === "terminal" ? "active" : ""}
            onClick={() => setTab("terminal")}
            onKeyDown={handleTabKeyDown}
          >
            <TerminalSquare aria-hidden size={13} />
            Commands
            {commandTools.length > 0 && <span>{commandTools.length}</span>}
          </button>
          {workspaceId && (
            <button
              role="tab"
              id="runtime-tab-shell"
              aria-controls="runtime-panel-body"
              aria-selected={tab === "shell"}
              tabIndex={tab === "shell" ? 0 : -1}
              className={tab === "shell" ? "active" : ""}
              onClick={() => setTab("shell")}
              onKeyDown={handleTabKeyDown}
            >
              <SquareTerminal aria-hidden size={13} />
              Shell
              {isRunning(shell) && <span>on</span>}
            </button>
          )}
          <button
            role="tab"
            id="runtime-tab-problems"
            aria-controls="runtime-panel-body"
            aria-selected={tab === "problems"}
            tabIndex={tab === "problems" ? 0 : -1}
            className={tab === "problems" ? "active" : ""}
            onClick={() => setTab("problems")}
            onKeyDown={handleTabKeyDown}
          >
            <CircleX aria-hidden size={13} />
            Problems
            {errors.length > 0 && <span className="alert">{errors.length}</span>}
          </button>
        </div>
        <div className="runtime-panel-actions">
          {tab === "shell" && isRunning(shell) && (
            <button onClick={() => void endShell()}>
              <Square aria-hidden size={11} />
              End shell
            </button>
          )}
          <button
            onClick={onClose}
            aria-label="Close runtime panel"
            title={isRunning(shell) ? "Close (your shell keeps running)" : "Close"}
          >
            <X aria-hidden size={14} />
          </button>
        </div>
      </header>
      <div
        className="runtime-panel-body"
        role="tabpanel"
        id="runtime-panel-body"
        aria-labelledby={`runtime-tab-${tab}`}
      >
        {tab === "terminal" &&
          (commandTools.length ? (
            commandTools.map((item) => (
              <article key={item.id}>
                <header>
                  <code title={commandText(item)}>{commandText(item)}</code>
                  <span className={item.status}>
                    {item.status === "running" && <LoaderCircle aria-hidden size={11} />}
                    {TOOL_STATE_LABEL[item.status]}
                  </span>
                </header>
                <pre>
                  {item.liveOutput ||
                    item.result ||
                    (item.status === "running" ? "Waiting for output…" : "No output.")}
                </pre>
              </article>
            ))
          ) : (
            <RuntimeEmpty
              title="No terminal output"
              text="Approved commands and tests stream here while they run."
            />
          ))}
        {tab === "shell" &&
          workspaceId &&
          (shellOpen ? (
            <Suspense fallback={<Skeleton rows={4} label="Loading the terminal" />}>
              <TerminalView workspaceId={workspaceId} />
            </Suspense>
          ) : (
            <div className="runtime-empty">
              <strong>Your own shell, in this workspace</strong>
              <span>
                A terminal for you, not the agent. It runs on this computer in the workspace folder,
                without Flow's keys, and stays open until you end it.
              </span>
              <button className="secondary-action" onClick={() => setShellAskedIn(workspaceId)}>
                Open a shell
              </button>
            </div>
          ))}
        {tab === "problems" &&
          (errors.length ? (
            errors.map((item) => (
              <p className="runtime-problem" key={item.id}>
                <CircleX aria-hidden size={13} />
                {item.message}
              </p>
            ))
          ) : (
            <RuntimeEmpty
              title="No problems"
              text="Provider, tool, verification, and persistence errors appear here."
            />
          ))}
      </div>
    </section>
  );
}

function isRunningCommand(item: TimelineItem): boolean {
  return (
    item.kind === "tool" &&
    item.status === "running" &&
    (item.name === "run_command" || item.name === "run_tests")
  );
}

/** The command itself, where the call says which; else what it was. */
function commandText(card: ToolCard): string {
  const command = card.args.command;
  if (typeof command === "string" && command.trim()) return command.replace(/\s+/g, " ").trim();
  return card.name === "run_tests" ? "Run the tests" : "Run a command";
}

function RuntimeEmpty({ title, text }: { title: string; text: string }) {
  return (
    <div className="runtime-empty">
      <strong>{title}</strong>
      <span>{text}</span>
    </div>
  );
}
