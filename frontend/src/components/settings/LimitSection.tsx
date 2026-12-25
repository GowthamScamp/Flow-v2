import { NumberRow, type DraftProps } from "./rows";
import { useApp } from "../../store/app";

/** Agent turn, context, output, and retry ceilings. */
export function LimitSection({ draft, setDraft }: DraftProps) {
  const agent = draft.agent;
  const providers = useApp((state) => state.bootstrap?.providers);
  const patch = (next: Partial<typeof agent>) =>
    setDraft({ ...draft, agent: { ...agent, ...next } });

  return (
    <div className="settings-stack">
      <label className="permission-row">
        <span>Summary model for long histories</span>
        <select
          value={agent.compaction_provider_id ?? ""}
          onChange={(event) => patch({ compaction_provider_id: event.target.value || null })}
        >
          <option value="">Use the same model</option>
          {providers
            ?.filter((provider) => provider.enabled)
            .map((provider) => (
              <option key={provider.id} value={provider.id}>
                {provider.name} · {provider.model}
              </option>
            ))}
        </select>
      </label>
      <p className="settings-hint">
        When a task outgrows the context window, Flow summarises its older messages with this model.
        A cheaper one is enough: a summary is at most 512 tokens, and is counted in Settings →
        Usage.
      </p>
      <NumberRow
        label="Maximum agent turns"
        value={agent.max_turns}
        min={1}
        max={200}
        onChange={(max_turns) => patch({ max_turns })}
      />
      <p className="settings-hint">
        One turn is one answer from the model, with the tools it calls. The agent stops at this many
        and says so.
      </p>
      <NumberRow
        label="Context window (tokens)"
        value={agent.context_window}
        min={1024}
        max={10_000_000}
        onChange={(context_window) => patch({ context_window })}
      />
      <p className="settings-hint">
        A ceiling for every model: one with a smaller window uses its own. Models on this computer
        also keep to a limit of their own, under Local model (Ollama).
      </p>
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
