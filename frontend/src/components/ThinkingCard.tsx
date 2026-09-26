import { Brain, ChevronDown, ChevronRight } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { ThinkingCard as ThinkingCardItem } from "../store/session";

/**
 * Matches backend/app/agent/budget.py's _CHARS_PER_TOKEN.
 *
 * Only used when the provider does not report a reasoning split of its own --
 * Ollama, for instance, folds thinking into eval_count. A count derived this
 * way is always rendered with a leading "~", because presenting an estimate as
 * an exact figure is worse than showing nothing.
 */
const CHARS_PER_TOKEN = 4;

function approximateTokens(text: string): number {
  return Math.max(1, Math.floor(text.length / CHARS_PER_TOKEN));
}

function formatElapsed(ms: number): string {
  return ms < 1_000 ? `${ms}ms` : `${(ms / 1_000).toFixed(1)}s`;
}

export function ThinkingCard({ card }: { card: ThinkingCardItem }) {
  // Live reasoning is the progress indicator, so expose it immediately. A card
  // loaded from completed history remains collapsed until the user opens it.
  const [open, setOpen] = useState(card.streaming);
  const wasStreaming = useRef(card.streaming);

  useEffect(() => {
    if (card.streaming !== wasStreaming.current) {
      // A new live phase opens automatically; the first answer token seals and
      // collapses it. Manual toggles remain respected between transitions.
      setOpen(card.streaming);
      wasStreaming.current = card.streaming;
    }
  }, [card.streaming]);

  // Re-rendered on a timer only while thinking is live, so a finished card
  // costs nothing. endedAt is set by the reducer the moment the first answer
  // token arrives, which is when thinking actually stopped.
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!card.streaming) return undefined;
    const tick = window.setInterval(() => setNow(Date.now()), 200);
    return () => window.clearInterval(tick);
  }, [card.streaming]);

  const elapsed = (card.endedAt ?? (card.streaming ? now : card.startedAt)) - card.startedAt;
  const exact = card.tokens != null;
  const tokens = exact ? card.tokens : approximateTokens(card.text);
  const tokenLabel = `${exact ? "" : "~"}${tokens?.toLocaleString()} thinking tokens`;

  return (
    <div className={`thinking-card ${card.streaming ? "streaming" : "done"}`}>
      <button onClick={() => setOpen((value) => !value)} aria-expanded={open}>
        <span className="thinking-card-icon" aria-hidden>
          <Brain aria-hidden size={14} />
        </span>
        <span className="thinking-card-name">
          {card.streaming ? "Thinking" : "Thought"}
        </span>
        <span
          className="thinking-card-tokens"
          // Screen readers should not be told a rough number is a precise one.
          title={exact ? "Reported by the provider" : "Approximate, from length"}
        >
          {tokenLabel}
        </span>
        {elapsed >= 100 && (
          <span className="thinking-card-elapsed">{formatElapsed(elapsed)}</span>
        )}
        {open ? <ChevronDown aria-hidden size={14} /> : <ChevronRight aria-hidden size={14} />}
      </button>

      {open && (
        <div className="thinking-card-body">
          <pre aria-live={card.streaming ? "polite" : "off"}>
            {card.text}
            {card.streaming && <span className="caret">▋</span>}
          </pre>
        </div>
      )}
    </div>
  );
}
