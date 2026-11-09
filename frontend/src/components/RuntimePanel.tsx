import { CircleX, LoaderCircle, SquareTerminal, TerminalSquare, X } from "lucide-react";
import { lazy, Suspense, useMemo, useState } from "react";
import { isProblem, useSession, type ToolCard } from "../store/session";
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
  const [tab, setTab] = useState<"terminal" | "shell" | "problems">("terminal");
  const [shellOpen, setShellOpen] = useState(false);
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
        <button onClick={onClose} aria-label="Close runtime panel">
          <X aria-hidden size={14} />
        </button>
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
                  <code>{item.name}</code>
                  <span className={item.status}>
                    {item.status === "running" && <LoaderCircle aria-hidden size={11} />}
                    {item.status}
                  </span>
                </header>
                <pre>{item.liveOutput || item.result || "Waiting for output…"}</pre>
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
                A terminal for you, not the agent: it runs on this computer in the workspace folder,
                without the backend's credentials in its environment.
              </span>
              <button className="secondary-action" onClick={() => setShellOpen(true)}>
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

function RuntimeEmpty({ title, text }: { title: string; text: string }) {
  return (
    <div className="runtime-empty">
      <strong>{title}</strong>
      <span>{text}</span>
    </div>
  );
}
