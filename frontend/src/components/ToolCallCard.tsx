import { useEffect, useRef, useState } from "react";
import { ChevronDown, ChevronRight, TerminalSquare } from "lucide-react";
import type { DocumentCitation, LiveSource, ToolCard } from "../store/session";
import { SourceChipRow } from "./SourceCard";

/**
 * The single most useful argument to show in the collapsed header.
 *
 * The header used to list argument *names* -- `(path, pattern)` -- which is the
 * one part of a call that is already implied by the tool name. What identifies
 * a call is the value: which file, which command, which query.
 */
function summarize(args: Record<string, unknown>): string {
  const PREFERRED = [
    "path", "file_path", "command", "query", "pattern", "url", "name", "action",
  ];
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
  const argKeys = Object.keys(card.args);
  const output = card.liveOutput ?? card.result;
  const summary = summarize(card.args);

  // Timed on the client rather than over the wire: the protocol carries no
  // per-call duration, and the mount is the first moment the reader could
  // have seen the call start anyway.
  const startedAt = useRef(Date.now());
  const [elapsed, setElapsed] = useState<number | null>(null);
  useEffect(() => {
    if (card.status === "running") {
      const tick = window.setInterval(
        () => setElapsed(Date.now() - startedAt.current),
        200
      );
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
      <button onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className={`tool-card-dot ${card.status}`} aria-hidden />
        <span className="tool-card-name">{card.name}</span>
        <span className="tool-card-args">{summary}</span>
        {elapsed !== null && elapsed >= 100 && (
          <span className="tool-card-elapsed">{formatElapsed(elapsed)}</span>
        )}
        <span className="tool-card-status">{card.status}</span>
        {open ? <ChevronDown aria-hidden size={14} /> : <ChevronRight aria-hidden size={14} />}
      </button>

      {open && (
        <div className="tool-card-body">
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
      <SourceChipRow sources={sources} documents={documents} />
    </div>
  );
}
