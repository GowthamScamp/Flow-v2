import { useEffect, useState } from "react";
import { ChevronDown, ChevronRight, TerminalSquare } from "lucide-react";
import type { LiveSource, ToolCard } from "../store/session";
import { SourceChipRow } from "./SourceCard";

/** A collapsible card for one tool call: name + args, expandable to the result. */
export function ToolCallCard({
  card,
  sources = [],
}: {
  card: ToolCard;
  /** Research sources this call registered, rendered as chips beneath it. */
  sources?: LiveSource[];
}) {
  const [open, setOpen] = useState(card.status === "error");
  const argKeys = Object.keys(card.args);
  const output = card.liveOutput ?? card.result;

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
        <span className="tool-card-args">
          {argKeys.length ? `(${argKeys.join(", ")})` : "()"}
        </span>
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
      <SourceChipRow sources={sources} />
    </div>
  );
}
