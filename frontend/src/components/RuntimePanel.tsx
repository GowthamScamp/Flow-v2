import { CircleX, LoaderCircle, TerminalSquare, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useSession, type ToolCard } from "../store/session";
import { handleTabKeyDown } from "./tabKeyboard";

export function RuntimePanel({ onClose }: { onClose: () => void }) {
  const timeline = useSession((state) => state.timeline);
  const [tab, setTab] = useState<"terminal" | "problems">("terminal");
  const commandTools = useMemo(
    () =>
      timeline.filter(
        (item): item is ToolCard =>
          item.kind === "tool" &&
          (item.name === "run_command" || item.name === "run_tests")
      ),
    [timeline]
  );
  const errors = useMemo(
    () => timeline.filter((item) => item.kind === "error"),
    [timeline]
  );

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
            Terminal
            {commandTools.length > 0 && <span>{commandTools.length}</span>}
          </button>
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
                    {item.status === "running" && (
                      <LoaderCircle aria-hidden size={11} />
                    )}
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
