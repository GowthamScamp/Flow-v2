import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, TerminalSquare } from "lucide-react";
import type { DocumentCitation, LiveSource, ToolCard } from "../store/session";
import { SourceChipRow } from "./SourceCard";
import { ToolImageStrip } from "./ToolImages";
import { backend } from "../api/client";
import { toolChange, toolVerb } from "../lib/toolLine";

/**
 * The single most useful argument to show in the collapsed header.
 *
 * The header used to list argument *names* -- `(path, pattern)` -- which is the
 * one part of a call that is already implied by the tool name. What identifies
 * a call is the value: which file, which command, which query.
 */
function summarize(args: Record<string, unknown>): string {
  const PREFERRED = ["path", "file_path", "command", "query", "pattern", "url", "name", "action"];
  const key =
    PREFERRED.find((candidate) => typeof args[candidate] === "string" && args[candidate]) ??
    Object.keys(args).find((candidate) => typeof args[candidate] === "string");
  if (!key) {
    const count = Object.keys(args).length;
    return count ? `${count} argument${count === 1 ? "" : "s"}` : "";
  }
  const value = String(args[key]);
  return value.length > 72 ? `${value.slice(0, 71)}…` : value;
}

/** Elapsed time, at a precision that matches how long the call actually took. */
function formatElapsed(ms: number): string {
  if (ms < 1000) return `${Math.round(ms)}ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(1)}s`;
  const minutes = Math.floor(ms / 60_000);
  return `${minutes}m ${Math.round((ms % 60_000) / 1000)}s`;
}

const DECISION_LABEL: Record<string, string> = {
  policy_allow: "Allowed by your permission settings",
  approved: "Approved by you",
  approved_session: "Approved for this session",
  rejected: "Rejected by you",
  denied: "Denied by your permission settings",
  // An unanswered approval and an over-long run both end this way; the
  // result below says which.
  timed_out: "Timed out",
};

/** How a call was allowed or refused, in words rather than the audit code. */
function decisionLabel(decision: string): string {
  return DECISION_LABEL[decision] ?? decision.replaceAll("_", " ");
}

/** A collapsible card for one tool call: name + args, expandable to the result. */
export function ToolCallCard({
  card,
  sources = [],
  documents = [],
}: {
  card: ToolCard;
  /** Research sources this call registered, rendered as chips beneath it. */
  sources?: LiveSource[];
  /** Library documents this call drew passages from. */
  documents?: DocumentCitation[];
}) {
  const [open, setOpen] = useState(card.status === "error");
  const [fullOutput, setFullOutput] = useState<string | null>(null);
  const [outputStatus, setOutputStatus] = useState("");
  const argKeys = Object.keys(card.args);
  const output = fullOutput ?? card.liveOutput ?? card.result;
  const summary = summarize(card.args);
  const change = toolChange(card);

  // A finished call shows the duration the server measured (B-017). The
  // client timer only covers a call still running: a card remounted by the
  // virtualized list, or restored after a reload, has no start time of its
  // own to measure from.
  const startedAt = useRef(Date.now());
  const [elapsed, setElapsed] = useState<number | null>(null);
  useEffect(() => {
    if (card.status === "running") {
      const tick = window.setInterval(() => setElapsed(Date.now() - startedAt.current), 200);
      return () => window.clearInterval(tick);
    }
    setElapsed(Date.now() - startedAt.current);
    return undefined;
  }, [card.status]);

  useEffect(() => {
    if (card.status === "error" || (card.status === "running" && card.liveOutput)) {
      setOpen(true);
    }
  }, [card.liveOutput, card.status]);

  return (
    <div className={`tool-card ${card.status}`}>
      <button
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-label={`${card.name} ${summary} ${card.status}`}
      >
        <span className={`tool-card-dot ${card.status}`} aria-hidden />
        <span className="tool-card-name" title={card.name}>
          {toolVerb(card.name)}
        </span>
        <span className="tool-card-args">{summary}</span>
        {change && <span className="tool-card-change">{change}</span>}
        {card.durationMs !== undefined && card.status !== "running"
          ? card.durationMs >= 100 && (
              <span className="tool-card-elapsed">{formatElapsed(card.durationMs)}</span>
            )
          : card.status === "running" &&
            elapsed !== null &&
            elapsed >= 100 && <span className="tool-card-elapsed">{formatElapsed(elapsed)}</span>}
        {card.status !== "ok" && <span className="tool-card-status">{card.status}</span>}
        {open ? <ChevronDown aria-hidden size={14} /> : <ChevronRight aria-hidden size={14} />}
      </button>

      {open && (
        <div className="tool-card-body">
          {card.decision && <p>{decisionLabel(card.decision)}</p>}
          {card.outputRunId && (
            <button
              disabled={outputStatus === "Loading…"}
              onClick={() => {
                setOutputStatus("Loading…");
                void backend
                  .toolOutput(card.outputRunId!, card.toolCallId)
                  .then((result) => {
                    setFullOutput(result.content);
                    setOutputStatus(
                      result.truncated
                        ? "Retained output reached its size limit."
                        : "Full retained output loaded.",
                    );
                  })
                  .catch((error: unknown) =>
                    setOutputStatus(error instanceof Error ? error.message : String(error)),
                  );
              }}
            >
              View full output
            </button>
          )}
          {outputStatus && <p role="status">{outputStatus}</p>}
          {argKeys.length > 0 && (
            <div>
              <div className="tool-card-label">input</div>
              <pre>{JSON.stringify(card.args, null, 2)}</pre>
            </div>
          )}
          {output !== undefined && (
            <div>
              <div className="tool-card-label">
                <TerminalSquare aria-hidden size={12} />
                {card.status === "running" ? "live output" : "output"}
              </div>
              <pre className="output" aria-live={card.status === "running" ? "polite" : "off"}>
                {output}
                {card.status === "running" && <span className="caret">▋</span>}
              </pre>
            </div>
          )}
        </div>
      )}
      {/* Screenshots stay in view, open or closed: they are what the step saw. */}
      {card.images?.length ? (
        <ToolImageStrip images={card.images} what={toolVerb(card.name)} />
      ) : null}
      <SourceChipRow sources={sources} documents={documents} />
    </div>
  );
}
