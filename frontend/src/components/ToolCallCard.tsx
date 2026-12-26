import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, TerminalSquare } from "lucide-react";
import {
  useSession,
  type DocumentCitation,
  type LiveSource,
  type ToolCard,
} from "../store/session";
import { SourceChipRow } from "./SourceCard";
import { ToolImageStrip } from "./ToolImages";
import { backend } from "../api/client";
import { TOOL_STATE_LABEL, toolChange, toolTarget, toolVerb } from "../lib/toolLine";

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
  rejected: "Rejected by you",
  denied: "Denied by your permission settings",
  // An unanswered approval and an over-long run both end this way; the
  // result below says which.
  timed_out: "Timed out",
};

/** How a call was allowed or refused, in words rather than the audit code. */
function decisionLabel(decision: string, noun: string): string {
  if (decision === "approved_session") return `Approved for this ${noun}`;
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
  const noun = useSession((state) => (state.mode === "coding" ? "session" : "task"));
  const verb = toolVerb(card.name);
  // The collapsed header names what the call was about, not its arguments.
  const summary = toolTarget(card.name, card.args);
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
        aria-label={`${[verb, summary].filter(Boolean).join(" ")}: ${TOOL_STATE_LABEL[card.status]}`}
      >
        <span className={`tool-card-dot ${card.status}`} aria-hidden />
        <span className="tool-card-name">{verb}</span>
        <span className="tool-card-args">{summary}</span>
        {change && <span className="tool-card-change">{change}</span>}
        {card.durationMs !== undefined && card.status !== "running"
          ? card.durationMs >= 100 && (
              <span className="tool-card-elapsed">{formatElapsed(card.durationMs)}</span>
            )
          : card.status === "running" &&
            elapsed !== null &&
            elapsed >= 100 && <span className="tool-card-elapsed">{formatElapsed(elapsed)}</span>}
        {card.status !== "ok" && (
          <span className="tool-card-status">{TOOL_STATE_LABEL[card.status]}</span>
        )}
        {open ? <ChevronDown aria-hidden size={14} /> : <ChevronRight aria-hidden size={14} />}
      </button>

      {open && (
        <div className="tool-card-body">
          {card.decision && <p>{decisionLabel(card.decision, noun)}</p>}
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
              {/* Not a live region: it is one growing text, read again from
                  the top at every line. The heading above says it is running. */}
              <pre className="output">
                {output}
                {card.status === "running" && <span className="caret" aria-hidden />}
              </pre>
            </div>
          )}
        </div>
      )}
      {/* Screenshots stay in view, open or closed: they are what the step saw. */}
      {card.images?.length ? <ToolImageStrip images={card.images} what={verb} /> : null}
      <SourceChipRow sources={sources} documents={documents} />
    </div>
  );
}
