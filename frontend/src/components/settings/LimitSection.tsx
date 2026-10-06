import { NumberRow, type DraftProps } from "./rows";
import { useApp } from "../../store/app";
import { PricingOverrides } from "./PricingOverrides";

/** Agent turn, context, output, and retry ceilings. */
export function LimitSection({ draft, setDraft }: DraftProps) {
  const agent = draft.agent;
  const providers = useApp((state) => state.bootstrap?.providers);
  const patch = (next: Partial<typeof agent>) =>
    setDraft({ ...draft, agent: { ...agent, ...next } });

  return (
    <div className="settings-stack">
      <label className="permission-row">
        <span>Conversation summary model</span>
        <select
          value={agent.compaction_provider_id ?? ""}
          onChange={(event) => patch({ compaction_provider_id: event.target.value || null })}
        >
          <option value="">Use the conversation model</option>
          {providers
            ?.filter((provider) => provider.enabled)
            .map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name} · {provider.model}
              </option>
            ))}
        </select>
      </label>
      <p>
        Select a cheaper configured model for summaries. Each summary reserves at most 512 output
        tokens and is included in usage accounting.
      </p>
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
      <PricingOverrides draft={draft} setDraft={setDraft} providers={providers ?? []} />
    </div>
  );
}
