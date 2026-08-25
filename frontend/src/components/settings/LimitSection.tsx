import { NumberRow, type DraftProps } from "./rows";

/** Agent turn, context, output, and retry ceilings. */
export function LimitSection({ draft, setDraft }: DraftProps) {
  const agent = draft.agent;
  const patch = (next: Partial<typeof agent>) =>
    setDraft({ ...draft, agent: { ...agent, ...next } });

  return (
    <div className="settings-stack">
      <NumberRow
        label="Maximum agent turns"
        value={agent.max_turns}
        min={1}
        max={200}
        onChange={(max_turns) => patch({ max_turns })}
      />
      <NumberRow
        label="Context window"
        value={agent.context_window}
        min={1024}
        max={10_000_000}
        onChange={(context_window) => patch({ context_window })}
      />
      <NumberRow
        label="Maximum output tokens"
        value={agent.max_output_tokens}
        min={1}
        max={1_000_000}
        onChange={(max_output_tokens) => patch({ max_output_tokens })}
      />
      <NumberRow
        label="Provider retries"
        value={agent.retry_count}
        min={0}
        max={10}
        onChange={(retry_count) => patch({ retry_count })}
      />
    </div>
  );
}
